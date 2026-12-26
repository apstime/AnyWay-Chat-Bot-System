from __future__ import annotations

import io
import re
import shutil
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from .moderation import detect_components, needs_moderation
from .registry import BLOCKED_DIRNAME, IMPORTERS_DIRNAME, WORK_DIRNAME

__all__ = [
    "InstallError",
    "parse_github_url",
    "normalize_url",
    "download_github_zip",
    "install_bot",
    "install_bot_from_zip",
    "find_link_for_bot",
    "find_bot_by_link",
]

USER_AGENT = "AnyWayBotEngine/1.0"
_URL_RE = re.compile(
    r"^https?://(?:www\.)?github\.com/([^/\s]+)/([^/\s#?]+?)(?:\.git)?(?:/tree/([^/\s#?]+))?/?(?:[#?].*)?$",
    re.IGNORECASE,
)


class InstallError(Exception):
    pass


def parse_github_url(url: str) -> tuple[str, str, str]:
    text = (url or "").strip()
    if not text:
        raise InstallError("пустая ссылка")
    if not re.match(r"^https?://", text):
        text = "https://" + text
    m = _URL_RE.match(text)
    if not m:
        raise InstallError(f"не похоже на ссылку GitHub-репозитория: {url!r}")
    owner, repo, ref = m.group(1), m.group(2), m.group(3) or ""
    repo = repo[:-4] if repo.lower().endswith(".git") else repo
    return owner, repo, ref


def normalize_url(url: str) -> str:
    owner, repo, ref = parse_github_url(url)
    base = f"https://github.com/{owner}/{repo}"
    if ref:
        base += f"/tree/{ref}"
    return base


def download_github_zip(url: str, timeout: float = 30.0, opener=None) -> bytes:
    owner, repo, ref = parse_github_url(url)
    refs = [ref] if ref else ["main", "master"]
    opener = opener or urllib.request.urlopen
    last_error = ""
    for branch in refs:
        zip_url = f"https://codeload.github.com/{owner}/{repo}/zip/refs/heads/{branch}"
        req = urllib.request.Request(zip_url, headers={"User-Agent": USER_AGENT})
        try:
            with opener(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                last_error = f"ветка {branch} не найдена"
                continue
            raise InstallError(f"GitHub вернул HTTP {exc.code} для {zip_url}")
        except Exception as exc:
            raise InstallError(f"не удалось скачать {zip_url}: {exc}")
    raise InstallError(f"репозиторий {owner}/{repo} недоступен: {last_error}")


def _safe_folder_name(value: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]', "_", value or "").strip()
    return cleaned or "bot"


def _safe_extract(zf: zipfile.ZipFile, dest: Path):
    dest_root = dest.resolve()
    for info in zf.infolist():
        target = (dest_root / info.filename).resolve()
        try:
            target.relative_to(dest_root)
        except ValueError:
            raise InstallError(f"подозрительный путь в архиве: {info.filename!r}")
    zf.extractall(dest_root)


def _find_bot_root(tmp: Path) -> Path:
    candidates = [tmp] + [p for p in tmp.iterdir() if p.is_dir()]
    for candidate in candidates:
        if (candidate / "profile" / "id.txt").is_file():
            return candidate
    raise InstallError("в репозитории нет структуры бота: не найден profile/id.txt в корне")


def install_bot_from_zip(bots_root: str | Path, zip_source, url: str, force: bool = False) -> dict:
    bots_root = Path(bots_root)
    work_dir = bots_root / WORK_DIRNAME
    importers_dir = bots_root / IMPORTERS_DIRNAME
    work_dir.mkdir(parents=True, exist_ok=True)
    importers_dir.mkdir(parents=True, exist_ok=True)
    normalized = normalize_url(url)
    tmp = Path(tempfile.mkdtemp(prefix="awbs-install-"))
    try:
        if isinstance(zip_source, (bytes, bytearray)):
            zf_handle = zipfile.ZipFile(io.BytesIO(zip_source))
        else:
            zf_handle = zipfile.ZipFile(Path(zip_source))
        with zf_handle as zf:
            _safe_extract(zf, tmp)
        root = _find_bot_root(tmp)
        bot_id = (root / "profile" / "id.txt").read_text(encoding="utf-8-sig").strip()
        if not bot_id:
            _, repo, _ = parse_github_url(url)
            bot_id = repo
        folder = _safe_folder_name(bot_id)
        engine_root = bots_root.parent
        components = detect_components(root)
        blocked_reasons = needs_moderation(root, engine_root)
        blocked = bool(blocked_reasons)
        blocked_dir = bots_root / BLOCKED_DIRNAME
        blocked_dir.mkdir(parents=True, exist_ok=True)
        dest_dir = blocked_dir if blocked else work_dir
        target = dest_dir / folder
        existing = [p for p in (work_dir / folder, blocked_dir / folder) if p.exists()]
        if existing:
            if not force:
                raise InstallError(f"бот {bot_id!r} уже установлен: {existing[0]} (используйте --force для переустановки)")
            for old in existing:
                shutil.rmtree(old)
        shutil.copytree(root, target)
        link_file = importers_dir / f"{folder}.txt"
        link_file.write_text(normalized + "\n", encoding="utf-8")
        try:
            from .users import UserStore

            UserStore(engine_root).ensure_bot(bot_id)
        except OSError:
            pass
        return {
            "id": bot_id,
            "folder": folder,
            "path": str(target),
            "url": normalized,
            "link": str(link_file),
            "blocked": blocked,
            "components": components,
            "reasons": blocked_reasons,
        }
    except zipfile.BadZipFile:
        raise InstallError("скачанный файл не является ZIP-архивом репозитория")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def install_bot(bots_root: str | Path, url: str, force: bool = False, timeout: float = 30.0) -> dict:
    data = download_github_zip(url, timeout=timeout)
    return install_bot_from_zip(bots_root, data, url, force=force)


def find_bot_by_link(bots_root: str | Path, url: str) -> str | None:
    try:
        normalized = normalize_url(url).rstrip("/").casefold()
    except InstallError:
        return None
    root = Path(bots_root) / IMPORTERS_DIRNAME
    if not root.is_dir():
        return None
    for path in sorted(root.glob("*.txt")):
        try:
            text = path.read_text(encoding="utf-8-sig").strip()
        except OSError:
            continue
        if not text:
            continue
        first = text.splitlines()[0].strip().rstrip("/").casefold()
        if first == normalized:
            return path.stem
    return None


def find_link_for_bot(bots_root: str | Path, bot_id: str) -> str | None:
    root = Path(bots_root) / IMPORTERS_DIRNAME
    if not root.is_dir() or not bot_id:
        return None
    target = (bot_id or "").strip().casefold()
    candidates = []
    exact = root / f"{bot_id.strip()}.txt"
    if exact.is_file():
        candidates.append(exact)
    for p in sorted(root.glob("*.txt")):
        if p not in candidates and p.stem.casefold() == target:
            candidates.append(p)
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8-sig")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if line:
                return line
    return None
