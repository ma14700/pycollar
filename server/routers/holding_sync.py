"""Manual exchange between the browser and a single versioned project file."""
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, ValidationError, model_validator

FILE = Path(__file__).resolve().parents[2] / "sync" / "holdings.json"
lock = Lock()


def local_only(request: Request, response: Response):
    allowed = {"127.0.0.1", "::1", "localhost"}
    origin = request.headers.get("origin")
    if (not request.client or request.client.host not in allowed
            or request.url.hostname not in allowed
            or request.headers.get("x-holdings-sync") != "1"
            or (origin and urlsplit(origin).hostname not in allowed)
            or request.headers.get("sec-fetch-site") == "cross-site"):
        raise HTTPException(403, "请通过本机地址打开项目")
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/api/holding-sync", dependencies=[Depends(local_only)])


class Holding(BaseModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    symbol: str = Field(pattern=r"^[A-Z]{1,6}\d{2}(0[1-9]|1[0-2])$")
    provider: Literal["tqsdk", "gm", "tdx"]
    strategy: Literal["A", "C", "C1", "C2"]
    side: Literal[-1, 1]
    lots: int = Field(gt=0)
    price: float = Field(gt=0, allow_inf_nan=False)
    tick: float = Field(gt=0, allow_inf_nan=False)
    entry_time: str = Field(pattern=r"^\d{4}-\d\d-\d\d \d\d:\d\d$")
    reentered: bool = False

    @model_validator(mode="after")
    def validate_time(self):
        datetime.strptime(self.entry_time, "%Y-%m-%d %H:%M")
        return self


class Snapshot(BaseModel):
    version: Literal[1]
    saved_at: datetime | None
    holdings: list[Holding]

    @model_validator(mode="after")
    def unique_ids(self):
        if len({item.id for item in self.holdings}) != len(self.holdings):
            raise ValueError("重复持仓编号")
        return self


def read_file():
    if not FILE.exists():
        return Snapshot(version=1, saved_at=None, holdings=[])
    try:
        return Snapshot.model_validate_json(FILE.read_bytes())
    except ValidationError as exc:
        raise HTTPException(409, "项目持仓文件格式错误，已停止同步") from exc


@router.get("")
def preview():
    with lock:
        return read_file()


@router.put("")
def save(snapshot: Snapshot):
    with lock:
        if read_file().saved_at != snapshot.saved_at:
            raise HTTPException(409, "项目文件已变化，请重新打开持仓同步核对")
        snapshot.saved_at = datetime.now(timezone.utc)
        FILE.parent.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=FILE.parent, delete=False) as tmp:
            path = Path(tmp.name)
        try:
            path.write_text(snapshot.model_dump_json(indent=2) + "\n", encoding="utf-8")
            os.replace(path, FILE)
        finally:
            path.unlink(missing_ok=True)
        return snapshot
