from __future__ import annotations

import time

from fastapi import APIRouter, Request

from infernet.api.schemas import Model, ModelList

router = APIRouter()


@router.get("/models", response_model=ModelList)
async def list_models(request: Request) -> ModelList:
    state = request.app.state.infernet
    now = int(time.time())
    return ModelList(data=[Model(id=m, created=now) for m in state.scheduler.available_models()])
