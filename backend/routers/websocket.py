from collections import defaultdict
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from auth import auth_enabled, user_from_token

router = APIRouter(prefix="/api/v1", tags=["websocket"])


class ConnectionManager:
    def __init__(self):
        self.connections: dict[str, set] = defaultdict(set)
        self.global_connections: set = set()   # dashboard overview — receives all patient events

    async def connect(self, patient_id: str, ws: WebSocket):
        await ws.accept()
        self.connections[patient_id].add(ws)

    async def connect_global(self, ws: WebSocket):
        await ws.accept()
        self.global_connections.add(ws)

    def disconnect(self, patient_id: str, ws: WebSocket):
        self.connections[patient_id].discard(ws)
        if not self.connections[patient_id]:
            self.connections.pop(patient_id, None)

    def disconnect_global(self, ws: WebSocket):
        self.global_connections.discard(ws)

    async def broadcast(self, patient_id: str, message: dict):
        """Send to all connections for this patient, and to global listeners."""
        stale = []
        for ws in list(self.connections.get(patient_id, set())):
            try:
                await ws.send_json(message)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.disconnect(patient_id, ws)
        # mirror everything to global dashboard listeners
        await self.broadcast_global(message)

    async def broadcast_global(self, message: dict):
        """Send to all dashboard-overview listeners (e.g. the main dashboard page)."""
        stale = []
        for ws in list(self.global_connections):
            try:
                await ws.send_json(message)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.disconnect_global(ws)


manager = ConnectionManager()


@router.websocket("/ws/patients/{patient_id}")
async def patient_ws(patient_id: str, ws: WebSocket, token: str | None = None):
    """Per-patient WebSocket — receives telemetry and alert events for one patient."""
    # Browsers can't set headers on WebSockets, so the login token is passed as ?token=
    if auth_enabled() and not user_from_token(token):
        await ws.close(code=1008)
        return
    await manager.connect(patient_id, ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(patient_id, ws)
    except Exception:
        manager.disconnect(patient_id, ws)


@router.websocket("/ws/dashboard")
async def dashboard_ws(ws: WebSocket, token: str | None = None):
    """Global WebSocket for the dashboard overview — receives all patient events.

    The frontend dashboard page connects here to get live updates for every patient
    without opening one WebSocket per patient row in the table.
    """
    if auth_enabled() and not user_from_token(token):
        await ws.close(code=1008)
        return
    await manager.connect_global(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        manager.disconnect_global(ws)
    except Exception:
        manager.disconnect_global(ws)


async def broadcast_patient_telemetry(patient_id: str | None, payload: dict):
    if patient_id:
        await manager.broadcast(patient_id, payload)
    else:
        await manager.broadcast_global(payload)
