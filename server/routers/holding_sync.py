"""Sync position tracking records through one versioned project file."""
import os
import tempfile
import subprocess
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
    strategy: Literal["A", "C", "C1", "C1+", "C2", "C2+", "C-ATR均衡"]
    side: Literal[-1, 1]
    lots: int = Field(gt=0)
    price: float = Field(gt=0, allow_inf_nan=False)
    tick: float = Field(gt=0, allow_inf_nan=False)
    entry_time: str = Field(pattern=r"^\d{4}-\d\d-\d\d \d\d:\d\d$")
    reentered: bool = False
    entry_reason: str = Field(default="", max_length=500)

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
        return write_file(snapshot)


def write_file(snapshot: Snapshot):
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


REPO = "https://github.com/ma14700/pycollar.git"
TRACKED = "sync/holdings.json"
SUBJECT = "Sync position watch holdings"


def git(*args, error="Git 操作失败，请检查本机仓库及 Git 用户配置"):
    try:
        result = subprocess.run(
            ["git", *args], cwd=FILE.parents[1], capture_output=True, check=True,
            timeout=30, env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return result.stdout.decode("utf-8", errors="replace").strip()
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(503, error) from None


def only_holdings(parent, commit):
    return (git("show", "-s", "--format=%P", commit) == parent
            and git("show", "-s", "--format=%s", commit) == SUBJECT
            and git("diff", "--name-only", parent, commit) == TRACKED)


def publish(snapshot):
    current = read_file()
    if current.saved_at != snapshot.saved_at:
        raise HTTPException(409, "项目文件已变化，请刷新页面后核对")
    if (git("branch", "--show-current") != "master"
            or git("remote", "get-url", "--push", "--all", "origin") != REPO
            or git("remote", "get-url", "origin") != REPO):
        raise HTTPException(409, "仅支持 ma14700/pycollar 的 master 分支，请检查 origin")
    if git("diff", "--cached", "--name-only", "--", TRACKED) or FILE.is_symlink():
        raise HTTPException(409, "持仓文件已暂存或存在异常，请先检查 Git 状态")
    git("ls-files", "--error-unmatch", "--", TRACKED)
    head = git("rev-parse", "HEAD")
    remote = git("ls-remote", "--exit-code", "origin", "refs/heads/master",
                 error="无法读取 GitHub，请检查网络和 Git 登录状态").split()[0]
    # A failed push may leave one or more snapshot-only commits to retry.
    parent = head
    while parent != remote:
        previous = git("show", "-s", "--format=%P", parent)
        if not previous or " " in previous or not only_holdings(previous, parent):
            raise HTTPException(409, "本机与 GitHub 版本不同，请先拉取更新或处理未推送的代码提交")
        parent = previous
    if git("rev-parse", "HEAD") != head or read_file() != current:
        raise HTTPException(409, "检查期间项目已更新，请刷新页面后核对")
    if current.holdings != snapshot.holdings or git("diff", "--name-only", "--", TRACKED):
        current = write_file(snapshot)
    if git("diff", "--name-only", "--", TRACKED):
        git("commit", "--only", "-m", SUBJECT, "--", TRACKED,
            error="持仓已写入项目，提交失败，请检查 Git 用户配置或仓库状态")
        commit = git("rev-parse", "HEAD")
        if not only_holdings(head, commit):
            raise HTTPException(409, "提交范围异常，未推送，请检查 Git 历史")
    else:
        commit = head
    if commit != remote:
        git("-c", "push.followTags=false", "push", "origin", commit + ":refs/heads/master",
            error="推送未确认，持仓已在本机提交。请检查网络、GitHub 登录或远端更新后重试")
    return {"snapshot": current, "commit": commit[:8], "pushed": commit != remote}


@router.post("/github")
def push_to_github(snapshot: Snapshot, request: Request):
    if request.headers.get("origin") not in {
        f"http://{host}:{port}" for host in ("127.0.0.1", "localhost") for port in (5173, 4173, 8000)
    }:
        raise HTTPException(403, "请使用本机项目页面同步")
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "正在同步，请稍后再试")
    try:
        return publish(snapshot)
    finally:
        lock.release()
