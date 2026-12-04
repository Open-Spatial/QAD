from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from qgis.core import QgsGeometry
from qgis.PyQt.QtCore import Qt

QAD_PARENT = Path(__file__).resolve().parents[2]
if str(QAD_PARENT) not in sys.path:
    sys.path.insert(0, str(QAD_PARENT))

from QAD import qad_getpoint
from QAD import qad_utils
from QAD.qad_getpoint import QadGetPoint, QadGetPointDrawModeEnum, QadGetPointSelectionModeEnum
from QAD.cmd.qad_pline_maptool import Qad_pline_maptool


class _Signal:
    def __init__(self) -> None:
        self._slots = []

    def connect(self, slot) -> None:
        self._slots.append(slot)

    def disconnect(self, slot) -> None:
        self._slots = [candidate for candidate in self._slots if candidate != slot]

    def emit(self) -> None:
        for slot in tuple(self._slots):
            slot()


class _SnappingUtils:
    def __init__(self) -> None:
        self.configChanged = _Signal()


class _Canvas:
    def __init__(self) -> None:
        self.layersChanged = _Signal()
        self._snapping_utils = _SnappingUtils()
        self.layers = []

    def snappingUtils(self) -> _SnappingUtils:
        return self._snapping_utils


class _Snapper:
    def __init__(self) -> None:
        self.layers = []

    def setSnapLayers(self, layers) -> None:
        self.layers = list(layers)


class _PointTool:
    def __init__(self) -> None:
        self.canvas = _Canvas()
        self._QadGetPoint__QadSnapper = _Snapper()

    def setSnapLayersFromQgis(self) -> None:
        QadGetPoint.setSnapLayersFromQgis(self)


def test_qad_point_tool_refreshes_snap_layers_after_canvas_layer_changes(monkeypatch) -> None:
    point_tool = _PointTool()
    node_layer = object()
    other_layer = object()
    monkeypatch.setattr(
        qad_getpoint.qad_utils,
        "getSnappableVectorLayers",
        lambda canvas: canvas.layers,
    )

    QadGetPoint.connectSnapLayerRefresh(point_tool)
    point_tool.canvas.layers = [node_layer]
    point_tool.canvas.layersChanged.emit()
    assert point_tool._QadGetPoint__QadSnapper.layers == [node_layer]

    point_tool.canvas.layers = [other_layer]
    point_tool.canvas.snappingUtils().configChanged.emit()
    assert point_tool._QadGetPoint__QadSnapper.layers == [other_layer]

    QadGetPoint.disconnectSnapLayerRefresh(point_tool)
    point_tool.canvas.layers = [node_layer]
    point_tool.canvas.layersChanged.emit()
    point_tool.canvas.snappingUtils().configChanged.emit()
    assert point_tool._QadGetPoint__QadSnapper.layers == [other_layer]


class _Layer:
    def __init__(self, properties=None) -> None:
        self._properties = properties or {}

    def customProperty(self, key, default=None):
        return self._properties.get(key, default)

    def type(self):
        return 1

    def hasScaleBasedVisibility(self):
        return False


class _CanvasConfig:
    def enabled(self):
        return False

    def mode(self):
        return 0


class _CanvasSnappingUtils:
    def config(self):
        return _CanvasConfig()


class _LayerCanvas:
    def __init__(self, layers) -> None:
        self._layers = layers

    def snappingUtils(self):
        return _CanvasSnappingUtils()

    def layers(self):
        return list(self._layers)


def test_display_only_layers_are_removed_from_qad_snap_targets(monkeypatch) -> None:
    source_layer = _Layer()
    highlight_layer = _Layer({"qad_disable_snapping": True})
    monkeypatch.setattr(qad_utils, "QgsMapLayer", SimpleNamespace(VectorLayer=1))

    layers = qad_utils.getSnappableVectorLayers(
        _LayerCanvas([source_layer, highlight_layer])
    )

    assert layers == [source_layer]


class _DynamicInput:
    isVisible = False

    def mouseMoveEvent(self, _position) -> None:
        pass

    def isActive(self) -> bool:
        return False


class _PointSelectionTool(_PointTool):
    def __init__(self, snap_layers, last_layer) -> None:
        super().__init__()
        self._QadGetPoint__QadSnapper = SimpleNamespace(
            getSnapLayers=lambda: snap_layers,
            getSnapPoint=lambda *_args: {},
            getExtLinearObjs=lambda: [],
            getParLines=lambda: [],
            getIntExtLinearObjs=lambda: [],
            getOSnapPointsForPolar=lambda: {},
            getOSnapLinesForPolar=lambda: [],
        )
        self._QadGetPoint__QadSnapPointsDisplayManager = SimpleNamespace(show=lambda *_args: None)
        self._QadGetPoint__geometryTypesAccordingToSnapType = (True, True, True)
        self._QadGetPoint__AutoSnap = 0
        self._QadGetPoint__PolarAddAngles = []
        self._QadGetPoint__oldSnapType = None
        self._QadGetPoint__startPoint = None
        self._QadGetPoint__OrthoMode = 0
        self.dynamicEditInput = _DynamicInput()
        self.tmpEntity = SimpleNamespace(clear=lambda: None)
        self.tmpGeometries = []
        self.tmpPoint = None
        self.tmpShiftKey = False
        self.lastLayerFound = last_layer
        self.layerCacheGeomsDict = None
        self.getSelectionMode = lambda: QadGetPointSelectionModeEnum.POINT_SELECTION
        self.getDrawMode = lambda: QadGetPointDrawModeEnum.NONE
        self.getRealPolarAng = lambda: None
        self.getRealPolarAngOffset = lambda: None
        self.toMapCoordinates = lambda position: position


class _Event:
    def pos(self):
        return (0, 0)

    def modifiers(self):
        return Qt.KeyboardModifier.NoModifier


class _DeletedLayer:
    def id(self):
        raise RuntimeError("deleted")


def test_point_selection_uses_snap_layers_and_ignores_excluded_last_layer(monkeypatch) -> None:
    source_layer = SimpleNamespace(id=lambda: "source")
    highlight_layer = SimpleNamespace(id=lambda: "highlight")
    seen = {}
    monkeypatch.setattr(qad_getpoint.QadVariables, "get", lambda _name: 1)
    monkeypatch.setattr(
        qad_utils,
        "getEntSel",
        lambda *args: seen.update(args=args) or None,
    )
    monkeypatch.setattr(qad_utils, "getGeomInBox", lambda *_args: None)
    tool = _PointSelectionTool([source_layer], highlight_layer)

    QadGetPoint.canvasMoveEventOnPointSel(tool, _Event())

    assert seen["args"][3] == [source_layer]
    assert seen["args"][9] is None


def test_point_selection_ignores_deleted_cached_layer(monkeypatch) -> None:
    source_layer = SimpleNamespace(id=lambda: "source")
    seen = {}
    monkeypatch.setattr(qad_getpoint.QadVariables, "get", lambda _name: 1)
    monkeypatch.setattr(
        qad_utils,
        "getEntSel",
        lambda *args: seen.update(args=args) or None,
    )
    monkeypatch.setattr(qad_utils, "getGeomInBox", lambda *_args: None)
    tool = _PointSelectionTool([source_layer], _DeletedLayer())

    QadGetPoint.canvasMoveEventOnPointSel(tool, _Event())

    assert seen["args"][3] == [source_layer]
    assert seen["args"][9] is None


@pytest.mark.parametrize("temporary", [False, True])
@pytest.mark.parametrize(
    "wkt,expected_timers",
    [("LINESTRING (0 0, 10 0)", 0), ("LINESTRING (10 0, 0 0)", 1),
     ("LINESTRING (0 0, 20 0)", 1)],
)
@pytest.mark.filterwarnings("error::DeprecationWarning")
def test_point_selection_compares_geometry_without_deprecated_api(
    monkeypatch, temporary, wkt, expected_timers,
) -> None:
    layer = SimpleNamespace(id=lambda: "source")
    geometry = QgsGeometry.fromWkt(wkt)
    timers = []
    references = []
    monkeypatch.setattr(qad_getpoint.QadVariables, "get", lambda _name: 1)
    monkeypatch.setattr(qad_getpoint.QTimer, "singleShot", lambda _delay, callback: timers.append(callback))
    monkeypatch.setattr(qad_utils, "getEntSel", lambda *_args: None if temporary else (
        SimpleNamespace(id=lambda: 1), layer,
    ))
    monkeypatch.setattr(qad_utils, "getGeomInBox", lambda *_args: geometry)
    tool = _PointSelectionTool([layer], None)
    tool.canvas.mapSettings = lambda: SimpleNamespace(destinationCrs=lambda: None)
    tool.tmpEntity.set = lambda *_args: None
    tool.tmpEntity.getGeometry = lambda *_args: geometry
    tool._QadGetPoint__prevGeom = QgsGeometry.fromWkt("LINESTRING (0 0, 10 0)")
    tool._QadGetPoint__csrRubberBand = None
    tool.asToolForMPolygon = False
    tool._Qad_pline_maptool__polylineTraceRubberBand = SimpleNamespace(reset=lambda: None)
    tool.getStartPoint = lambda: None
    tool.canvasMoveEventOnPointSel = lambda event: QadGetPoint.canvasMoveEventOnPointSel(tool, event)
    tool.toggleReferenceLines = lambda *args: references.append(args)

    Qad_pline_maptool.canvasMoveEvent(tool, _Event())

    assert len(timers) == expected_timers
    for callback in timers:
        callback()
    assert len(references) == expected_timers
    if references:
        assert references[0][0].isExactlyEqual(geometry)


def test_geometry_comparison_supports_qgis_40_without_new_api() -> None:
    other = object()
    calls = []
    old_geometry = SimpleNamespace(equals=lambda value: calls.append(value) or True)
    assert qad_getpoint._geomExactlyEqual(old_geometry, other) is True
    assert calls == [other]


def test_geometry_comparison_prefers_new_api_even_when_it_returns_false() -> None:
    def deprecated(_other):
        raise AssertionError("deprecated equals must not be called")

    geometry = SimpleNamespace(isExactlyEqual=lambda _other: False, equals=deprecated)
    assert qad_getpoint._geomExactlyEqual(geometry, object()) is False
