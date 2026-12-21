"""Drop-in wrapper around ``ort.InferenceSession`` that delegates failures to a coordinator.

The wrapper exposes the public surface of ``InferenceSession`` used in the
analyzer (``run``, ``get_providers``, ``get_inputs``, ``get_outputs``) so each
detector / classifier / SAM session-owner can hold one of these instead of a
raw session and not care about provider state.

Path normalization mitigation for the macOS Bug A failure:
``Path(model_path).resolve()`` is applied here once, before the session is
constructed, so all five session sites get the absolute-path mitigation for
free.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .provider_coordinator import ProviderCoordinator


def _cpu_only(providers) -> bool:
    """True when ``providers`` names no EP but the CPU (entries may be ``(name, options)``)."""
    return all((p[0] if isinstance(p, (tuple, list)) else p) == "CPUExecutionProvider" for p in providers)


class ResilientOnnxSession:
    """Thin pass-through to ``onnxruntime.InferenceSession`` with rebuild support.

    The coordinator is the only thing that calls ``_rebuild`` — the wrapper
    looks the session up via the coordinator after a recreate, so the detectors
    don't need to know anything about provider state.
    """

    def __init__(
        self,
        kind: str,
        model_path: Path | str,
        coord: "ProviderCoordinator",
        gpu_model_path: Path | str | None = None,
    ) -> None:
        # Normalize to an absolute path before handing it to ONNX Runtime. This
        # is the macOS Bug A mitigation — CoreML's graph-optimization path can
        # lose the model directory when it receives a relative path, leading to
        # ``Initializer ... model_path must not be empty``.
        self._kind = str(kind)
        self._path = Path(model_path).resolve()
        # Transformer towers: an alternative graph for GPU EPs (see
        # providers.tower_graph). ``model_path`` is then the CPU graph, which is
        # also what a failed GPU build falls back to.
        self._gpu_path = Path(gpu_model_path).resolve() if gpu_model_path else None
        self.model_path_used = str(self._path)
        self._coord = coord
        self._session: Any = None
        # Enhanced GPU mode: set when this session is on a vendor EP; ``_skip_vendor`` is set for
        # good once that EP failed here, so rebuilds stay on DirectML.
        self._vendor_active = False
        self._skip_vendor = False
        # Set when the DirectML device was lost: this session stays on the CPU for the process.
        self._apple_active = False
        self._force_cpu = False
        self._build()
        # Register with the coordinator so a single recreate_all() call walks
        # every ONNX session in the run — wrapper sessions AND classifier
        # sessions owned by pipeline.py.
        coord._register_session(self)

    @property
    def kind(self) -> str:
        return self._kind

    @property
    def uses_apple_graph(self) -> bool:
        return self._apple_active

    def on_directml(self) -> bool:
        """True while this session runs on a platform GPU EP (not a vendor EP, not the CPU)."""
        if self._vendor_active or self._force_cpu or self._session is None:
            return False
        try:
            return any(p != "CPUExecutionProvider" for p in self._session.get_providers())
        except Exception:
            return False

    def fall_back_to_cpu(self) -> None:
        """Rebuild this session on the CPU and keep it there."""
        self._force_cpu = True
        self._rebuild()

    def _build(self) -> None:
        from .providers import build_session  # lazy: ORT-free test environments import this module

        self._apple_active = False
        self.parallel_prompts = False
        was_vendor = self._vendor_active
        self._vendor_active = False
        if not self._force_cpu and self._build_vendor():
            return
        if was_vendor:  # rebuilt without the vendor EP (the run moved to CPU): not an error of the EP itself
            try:
                from .enhanced_gpu import note_vendor_left
                note_vendor_left(self._kind, "the run moved to the CPU", to="CPU")
            except Exception:
                pass
        providers = ["CPUExecutionProvider"] if self._force_cpu else self._coord.providers_for(self._kind)
        if (providers == ["CPUExecutionProvider"] and not self._force_cpu
                and getattr(self._coord, "dml_lost", False)):
            from .providers import CPU_PINNED_KINDS
            if self._kind not in CPU_PINNED_KINDS:
                self._coord.note_cpu_component(self._kind, "the GPU device was lost earlier in this run")
        if (not self._force_cpu and getattr(self._coord, "effective_use_gpu", False)
                and not getattr(self._coord, "dml_lost", False)):
            from .providers import apple_graph, apple_phase5_enabled, parallel_sam_enabled
            if (self._kind == "sam_dec" and providers == ["CPUExecutionProvider"]
                    and parallel_sam_enabled(self._path)):
                threads = "6" if apple_phase5_enabled() else "3"
                self._session = build_session(str(self._path), providers, kind=self._kind,
                                              config={"kestrel.sam_threads": threads})
                self.model_path_used = str(self._path)
                self.parallel_prompts = True
                return
            graph = apple_graph(self._kind, self._path)
            if graph is not None:
                opts = {"ModelFormat": "MLProgram", "MLComputeUnits": "CPUAndGPU"}
                try:
                    session = build_session(str(graph), [("CoreMLExecutionProvider", opts),
                                                         "CPUExecutionProvider"], kind=self._kind)
                    if "CoreMLExecutionProvider" not in session.get_providers():
                        raise RuntimeError("Core ML provider unavailable")
                    self._session = session
                    self._apple_active = True
                    self.model_path_used = str(graph)
                    return
                except Exception as exc:
                    from ..logging_utils import warn
                    warn(f"[providers] {graph.name} failed ({type(exc).__name__}), using CPU")
                    self._force_cpu = True
                    providers = ["CPUExecutionProvider"]
        # build_session records requested/actual providers + per-EP node
        # placement for the analysis log (see ml/providers.py).
        if self._gpu_path is None:
            try:
                self._session = build_session(str(self._path), providers, kind=self._kind)
            except Exception as e:
                if _cpu_only(providers):
                    raise
                # Some GPU drivers reject a graph when the session is created (DirectML
                # DmlGraphFusionHelper 80004005), before any run can trip the run-time
                # fallback. Without this the whole folder fails at load_models.
                self._session = self._build_cpu_after_gpu_failure(build_session, providers, e)
            self.model_path_used = str(self._path)
            return
        from .providers import tower_graph

        path, provs, cfg = tower_graph(providers, self._path, self._gpu_path)
        try:
            self._session = build_session(path, provs, kind=self._kind, config=cfg)
            self.model_path_used = path
        except Exception as e:
            if path == str(self._path) and provs == ["CPUExecutionProvider"]:
                raise
            try:
                from ..logging_utils import debug
                debug(f"[providers] {self._kind}: {Path(path).name} on {provs} failed "
                      f"({type(e).__name__}: {str(e)[:200]}); using {self._path.name} on CPU")
            except Exception:
                pass
            self._session = build_session(str(self._path), ["CPUExecutionProvider"], kind=self._kind)
            self.model_path_used = str(self._path)

    def _build_cpu_after_gpu_failure(self, build_session, providers, exc: BaseException):
        from ..logging_utils import debug

        reason = f"{type(exc).__name__}: {str(exc)[:200]}"
        debug(f"[providers] {self._kind}: {self._path.name} on {providers} failed to load ({reason}); using the CPU")
        session = build_session(str(self._path), ["CPUExecutionProvider"], kind=self._kind)
        note = getattr(self._coord, "note_cpu_component", None)
        if note is not None:
            note(self._kind, f"the GPU could not load this model ({reason})")
        return session

    def _build_vendor(self) -> bool:
        """Try the enhanced-GPU vendor EP for this model; False means use the normal providers."""
        if self._skip_vendor:
            return False
        try:
            from .providers import build_session
            # Towers use their fp16 GPU graph (with the constant-folding config) on the vendor EP too.
            if self._gpu_path is not None:
                from .providers import GPU_GRAPH_SESSION_CONFIG, _usable
                if not _usable(self._gpu_path):
                    return False
                path, cfg = self._gpu_path, dict(GPU_GRAPH_SESSION_CONFIG)
            else:
                path, cfg = self._path, None
            spec = self._coord.vendor_for(self._kind, path.name)
            if spec is None:
                return False
            self._session = build_session(str(path), [], kind=self._kind, config=cfg, vendor=spec)
            self.model_path_used = str(path)
            self._vendor_active = True
            try:
                from .enhanced_gpu import note_vendor_active
                note_vendor_active(self._kind, path.name)
            except Exception:
                pass
            return True
        except Exception as e:
            self._session = None
            self._skip_vendor = True
            try:
                from .enhanced_gpu import record_runtime_failure
                record_runtime_failure(self._kind, e)
            except Exception:
                pass
            return False

    def _rebuild(self) -> None:
        """Drop the current session and build a new one using the coordinator's
        current provider list. Called by the wrapper's ``recreate_sessions``
        path. Releasing the old session first matters for DML/CoreML, which
        hold device memory only as long as the C++ session object lives.

        The old session is restored if the build fails so that subsequent
        ``run()`` calls surface the original ONNX error rather than an
        uninformative ``AttributeError: 'NoneType' object has no attribute 'run'``.
        """
        old = self._session
        self._session = None  # Release so DML/CoreML can free device memory
        try:
            self._build()
        except Exception:
            self._session = old  # Restore: keeps run() errors meaningful
            raise

    # ---- pass-through API mirroring ort.InferenceSession ----

    def run(self, output_names, input_feed, run_options=None):
        try:
            return self._session.run(output_names, input_feed, run_options)
        except Exception as e:
            if self._apple_active:
                from ..logging_utils import warn
                warn(f"[providers] {self._kind} inference failed ({type(e).__name__}), retrying on CPU")
                self.fall_back_to_cpu()
                return self._session.run(output_names, input_feed, run_options)
            from .provider_coordinator import is_device_lost, readable_error
            # An ONNX Runtime message in a non-UTF-8 Windows code page arrives as
            # UnicodeDecodeError; recover its text so it can be classified and logged.
            err = readable_error(e)
            if not self._force_cpu and is_device_lost(err):
                # DirectML device lost: this session (and the other DirectML sessions) continue on the
                # CPU, and the same run is retried here, so the frame is neither lost nor saved empty.
                self._coord.handle_device_lost(self, err)
                return self._session.run(output_names, input_feed, run_options)
            if self._vendor_active and self._vendor_fallback(err):
                return self._session.run(output_names, input_feed, run_options)
            # Re-raise (unchanged unless its message had to be decoded). The coordinator
            # is consulted at the wrapper / per-image-retry level, NOT here, so we don't
            # double-handle.
            if err is e:
                raise
            raise err from e

    def _vendor_fallback(self, exc: BaseException) -> bool:
        """A vendor-EP run failed: rebuild this session on DirectML and let the caller retry once.
        (Device-lost errors are handled before this, in ``run``.)"""
        try:
            from .enhanced_gpu import record_runtime_failure
            record_runtime_failure(self._kind, exc)
        except Exception:
            pass
        self._skip_vendor = True
        try:
            self._rebuild()
        except Exception:
            return False
        return True

    def get_providers(self) -> list[str]:
        return list(self._session.get_providers())

    def get_inputs(self):
        return self._session.get_inputs()

    def get_outputs(self):
        return self._session.get_outputs()


__all__ = ["ResilientOnnxSession"]
