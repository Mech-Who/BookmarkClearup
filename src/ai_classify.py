"""AI-assisted bookmark classification supporting OpenAI, Anthropic Claude, and Google Gemini APIs."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
import json, os, re, threading, time
from pathlib import Path
from typing import Any, Callable
import requests

from src.entity import BookmarkFolder
from src.functional import _alloc_id, _dir_tuple, _fast_folder, copy_page, visit

DEFAULT_CONFIG_PATH = Path.home() / ".bookmarkclearup" / "ai_config.json"
API_FORMATS = ("openai", "anthropic", "gemini")
PROVIDER_PRESETS: dict[str, tuple[str, str, str]] = {
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini", "openai"), "claude": ("https://api.anthropic.com/v1", "claude-sonnet-4-5", "anthropic"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta", "gemini-2.5-flash", "gemini"), "deepseek": ("https://api.deepseek.com/v1", "deepseek-chat", "openai"),
    "qwen": ("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus", "openai"), "zhipu": ("https://open.bigmodel.cn/api/paas/v4", "glm-4-flash", "openai"),
    "ollama": ("http://localhost:11434/v1", "qwen2.5:7b", "openai"), "custom": ("", "", "openai"),
}
DEFAULT_CUSTOM_PROMPT = "按主题归类为简洁清晰的中文目录（最多 2 级，例如：开发/前端、工具/效率、学习/文档），尽量复用已有目录，避免过度细分。"
_SYSTEM_PROMPT = (
    "你是一个专业的浏览器书签整理助手。请根据书签的名称、URL 和当前目录，为每条书签分配一个合理的分类目录路径。\n严格要求：\n"
    "1. 必须返回合法的 JSON 对象，格式为：{\"items\": [{\"id\": 1, \"folder\": \"一级目录/二级目录\"}]}\n2. id 必须与输入完全一致，不得遗漏任何条目，不得编造新 id。\n"
    "3. folder 使用 '/' 分隔多级目录（如 '开发/文档'），若直接放在根目录则用空字符串 ''。不要以 '/' 开头或结尾。\n4. 不要在 JSON 之外输出多余解释文字。"
)
_CODE_BLOCK_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)

@dataclass(frozen=True)
class _ProtocolAdapter:
    label: str
    auth_header: str
    endpoint: Callable[[str, str], str]
    build_body: Callable[[AIConfig, list[dict[str, str]], bool], dict[str, Any]]
    parse: Callable[[dict[str, Any]], str]
    auth_prefix: str = ""
    extra_headers: tuple[tuple[str, str], ...] = ()
    supports_json_mode: bool = False

def _req_list(data: dict[str, Any], key: str, label: str) -> list[Any]:
    val = data.get(key)
    if not isinstance(val, list) or not val:
        raise RuntimeError(f"{label} API 响应缺少 {key} 字段：{str(data)[:200]}")
    return val

def _gemini_url(url: str, model: str) -> str:
    if ":generateContent" in url:
        return url
    if not model:
        raise ValueError("请先配置模型名称 (Model)")
    return f"{url if re.search(r'/v1(?:beta)?$', url) else f'{url}/v1beta'}/{model if model.startswith('models/') else f'models/{model}'}:generateContent"

def _build_split(cfg: AIConfig, msgs: list[dict[str, str]], expect_json: bool, *, gemini: bool) -> dict[str, Any]:
    sys_text = "\n\n".join(m["content"] for m in msgs if m.get("role") == "system")
    rest = [m for m in msgs if m.get("role") != "system"]
    if gemini:
        contents = [{"role": "model" if m.get("role") == "assistant" else "user", "parts": [{"text": m["content"]}]} for m in rest]
        gen_cfg = {"temperature": cfg.temperature, **({"responseMimeType": "application/json"} if expect_json else {})}
        return {"contents": contents, "generationConfig": gen_cfg, **({"systemInstruction": {"parts": [{"text": sys_text}]}} if sys_text else {})}
    chat = [{"role": "assistant" if m.get("role") == "assistant" else "user", "content": m["content"]} for m in rest]
    return {"model": cfg.model.strip(), "max_tokens": 4096, "temperature": cfg.temperature, "messages": chat, **({"system": sys_text} if sys_text else {})}

def _parse_gemini(data: dict[str, Any]) -> str:
    ps = _req_list(data, "candidates", "Gemini")[0].get("content", {}).get("parts", [])
    if not isinstance(ps, list):
        return ""
    texts = [str(p.get("text", "")) for p in ps if isinstance(p, dict) and not p.get("thought")]
    return "".join(texts) or "".join(str(p.get("text", "")) for p in ps if isinstance(p, dict))

_ADAPTERS: dict[str, _ProtocolAdapter] = {
    "openai": _ProtocolAdapter("模型", "Authorization", lambda u, _: u if u.endswith("/chat/completions") else f"{u}/chat/completions", lambda c, ms, j: {"model": c.model.strip(), "messages": ms, "temperature": c.temperature, **({"response_format": {"type": "json_object"}} if j else {})}, lambda d: "".join(p.get("text", "") for p in c if isinstance(p, dict)) if isinstance(c := _req_list(d, "choices", "模型")[0].get("message", {}).get("content", ""), list) else str(c), auth_prefix="Bearer ", supports_json_mode=True),
    "anthropic": _ProtocolAdapter("Claude", "x-api-key", lambda u, _: u if u.endswith("/messages") else (f"{u}/messages" if u.endswith("/v1") else f"{u}/v1/messages"), lambda c, ms, j: _build_split(c, ms, j, gemini=False), lambda d: "".join(b.get("text", "") for b in _req_list(d, "content", "Claude") if isinstance(b, dict) and b.get("type") == "text"), extra_headers=(("anthropic-version", "2023-06-01"),)),
    "gemini": _ProtocolAdapter("Gemini", "x-goog-api-key", _gemini_url, lambda c, ms, j: _build_split(c, ms, j, gemini=True), _parse_gemini, supports_json_mode=True),
}

@dataclass
class AIConfig:
    base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    model: str = "gpt-4o-mini"
    api_format: str = "openai"
    temperature: float = 0.2
    batch_size: int = 50
    timeout: int = 60
    custom_prompt: str = DEFAULT_CUSTOM_PROMPT
    preset: str = "openai"

    def normalized_endpoint(self) -> str:
        url = self.base_url.strip().rstrip("/")
        if not url:
            raise ValueError("请先配置模型 API 地址 (Base URL)")
        return _ADAPTERS.get(self.api_format.strip().lower() or "openai", _ADAPTERS["openai"]).endpoint(url, self.model.strip())

    def validate(self) -> None:
        if self.api_format not in API_FORMATS:
            raise ValueError(f"不支持的 API 协议类型：{self.api_format}")
        if not self.model.strip():
            raise ValueError("请先配置模型名称 (Model)")
        self.normalized_endpoint()
        if self.batch_size < 1 or self.timeout < 5:
            raise ValueError("批处理大小必须大于 0" if self.batch_size < 1 else "超时时间不能小于 5 秒")

def load_ai_config(path: Path | str | None = None) -> AIConfig:
    target = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    cfg = AIConfig(base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"), api_key=os.environ.get("OPENAI_API_KEY", ""))
    try: raw = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else None
    except (OSError, json.JSONDecodeError): return cfg
    if not isinstance(raw, dict): return cfg
    preset = str(raw.get("preset", cfg.preset))
    fmt = str(raw.get("api_format", PROVIDER_PRESETS[preset][2] if preset in PROVIDER_PRESETS else "openai"))
    return AIConfig(str(raw.get("base_url", cfg.base_url)), str(raw.get("api_key", cfg.api_key)), str(raw.get("model", cfg.model)), fmt if fmt in API_FORMATS else "openai", float(raw.get("temperature", cfg.temperature)), max(1, int(raw.get("batch_size", cfg.batch_size))), max(5, int(raw.get("timeout", cfg.timeout))), str(raw.get("custom_prompt", cfg.custom_prompt)), preset)

def save_ai_config(config: AIConfig, path: Path | str | None = None) -> Path:
    target = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(asdict(config), ensure_ascii=False, indent=2), encoding="utf-8")
    return target

def sanitize_folder_path(raw: str | None) -> tuple[str, ...]:
    return tuple(s for seg in str(raw).replace("\\", "/").split("/") if (s := seg.strip()) and s not in (".", "..")) if raw else ()

def _extract_json_object(text: str) -> dict[str, Any]:
    s = (m.group(1) if (m := _CODE_BLOCK_RE.search(text.strip())) else text).strip()
    if not s: raise ValueError("模型返回内容为空")
    lo, hi = s.find("{"), s.rfind("}")
    for cand in (s, s[lo : hi + 1] if 0 <= lo < hi else ""):
        try: parsed = json.loads(cand) if cand else None
        except json.JSONDecodeError: continue
        if isinstance(parsed, dict): return parsed
        if parsed is not None: raise ValueError("模型返回的最外层必须是 JSON 对象")
    raise ValueError(f"无法从模型输出中解析 JSON：{s[:200]}")

def _call_chat_completion(config: AIConfig, messages: list[dict[str, str]], *, expect_json: bool = True, post_fn: Callable[..., Any] = requests.post) -> str:
    config.validate()
    adapter, endpoint = _ADAPTERS[config.api_format], config.normalized_endpoint()
    headers = {"Content-Type": "application/json", **dict(adapter.extra_headers), **({adapter.auth_header: f"{adapter.auth_prefix}{k}"} if (k := config.api_key.strip()) else {})}
    resp = post_fn(endpoint, headers=headers, json=adapter.build_body(config, messages, expect_json), timeout=config.timeout)
    if expect_json and adapter.supports_json_mode and resp.status_code == 400:
        resp = post_fn(endpoint, headers=headers, json=adapter.build_body(config, messages, False), timeout=config.timeout)
    if resp.status_code >= 400:
        detail = resp.text.strip()[:300]
        hint = ""
        low = detail.lower()
        if resp.status_code in (403, 404) and any(k in low for k in ("logical_model_not_allowed", "request_rejected", "permission denied", "model_not_found", "not found")):
            hint = f"\n提示：当前模型「{config.model.strip()}」无权限或不可用，请更换为服务端允许的模型名称，或点击「拉取模型」查看可用模型。"
        raise RuntimeError(f"{adapter.label} API 请求失败 (HTTP {resp.status_code}): {detail}{hint}")
    try:
        return adapter.parse(resp.json())
    except ValueError as exc:
        raise RuntimeError(f"{adapter.label} API 返回了非 JSON 响应") from exc

_ENDPOINT_TAGS = {"openai": "openai-chat-completions", "anthropic": "anthropic-messages", "gemini": "gemini-generate-content"}

def fetch_available_models(config: AIConfig, *, get_fn: Callable[..., Any] = requests.get) -> list[str]:
    base = config.base_url.strip().rstrip("/")
    if not base:
        raise ValueError("请先配置模型 API 地址 (Base URL)")
    fmt = config.api_format.strip().lower() or "openai"
    adapter = _ADAPTERS.get(fmt, _ADAPTERS["openai"])
    if fmt == "gemini":
        url = base if base.endswith("/models") else f"{base if re.search(r'/v1(?:beta)?$', base) else f'{base}/v1beta'}/models"
    else:
        url = base if base.endswith("/models") else f"{base if re.search(r'/v1$', base) else f'{base}/v1'}/models"
    headers = {**dict(adapter.extra_headers), **({adapter.auth_header: f"{adapter.auth_prefix}{k}"} if (k := config.api_key.strip()) else {})}
    resp = get_fn(url, headers=headers, timeout=min(config.timeout, 15))
    if resp.status_code >= 400:
        raise RuntimeError(f"获取模型列表失败 (HTTP {resp.status_code}): {resp.text.strip()[:200]}")
    data = resp.json()
    raw = data.get("data") or data.get("models") or []
    tag = _ENDPOINT_TAGS.get(fmt)
    models: list[str] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        eps = item.get("endpoints")
        if tag and isinstance(eps, list) and tag not in eps:
            continue
        mid = str(item.get("id") or item.get("name") or "").removeprefix("models/").strip()
        if mid and mid not in models:
            models.append(mid)
    return models

def check_ai_connection(config: AIConfig, *, post_fn: Callable[..., Any] = requests.post) -> str:
    return _call_chat_completion(config, [{"role": "user", "content": "Reply with OK"}], expect_json=False, post_fn=post_fn).strip() or "OK"

def _classify_batch(config: AIConfig, batch_items: list[dict[str, Any]], existing_folders: list[str], *, post_fn: Callable[..., Any] = requests.post) -> dict[int, tuple[str, ...]]:
    payload = {"instructions": config.custom_prompt.strip() or DEFAULT_CUSTOM_PROMPT, "bookmarks": batch_items, **({"existing_folders": existing_folders[:80]} if existing_folders else {})}
    raw_items = _extract_json_object(_call_chat_completion(config, [{"role": "system", "content": _SYSTEM_PROMPT}, {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}], expect_json=True, post_fn=post_fn)).get("items")
    if not isinstance(raw_items, list):
        raise ValueError("模型返回的 JSON 缺少 items 列表")
    valid_ids, result = {it["id"] for it in batch_items}, {}
    for entry in raw_items:
        if isinstance(entry, dict) and "id" in entry:
            try: idx = int(entry["id"])
            except (TypeError, ValueError): continue
            if idx in valid_ids and idx not in result:
                result[idx] = sanitize_folder_path(entry.get("folder", ""))
    return result

@dataclass
class ClassificationResult:
    roots: dict[str, BookmarkFolder]
    total_bookmarks: int
    moved_bookmarks: int
    folder_count: int
    origin_map: dict[str, str]

def apply_ai_classification(roots: dict[str, BookmarkFolder], assignments: dict[tuple[str, int], tuple[str, ...]]) -> ClassificationResult:
    new_roots, origin_map, total, moved, all_folders, ts = {}, {}, 0, 0, set(), str(int(time.time()))
    for rname, root in roots.items():
        used, nxt = set(), [1]
        new_root = _fast_folder(root.name, None, _alloc_id(root.id, used, nxt), root._guid, root.date_added, root.date_last_used, ts, root.source, root.type, [])
        folders: dict[tuple[str, ...], BookmarkFolder] = {(): new_root}
        for ordinal, page in enumerate(visit(root), start=1):
            orig = _dir_tuple(page)
            target = assignments.get((rname, ordinal), orig)
            if (folder := folders.get(target)) is None:
                folder, prefix = new_root, ()
                for seg in target:
                    prefix += (seg,)
                    if (sub := folders.get(prefix)) is None:
                        sub = _fast_folder(seg, folder, _alloc_id(nxt[0], used, nxt), None, ts, ts, ts, "ai", "folder", [])
                        folder.children.append(sub)
                        folders[prefix] = sub
                        all_folders.add((rname, prefix))
                    folder = sub
            cloned = copy_page(page, folder)
            cloned.id = _alloc_id(cloned.id, used, nxt)
            folder.children.append(cloned)
            origin_map[str(cloned.id)] = "/".join(orig) if orig else "/"
            total, moved = total + 1, moved + (target != orig)
        new_roots[rname] = new_root
    return ClassificationResult(new_roots, total, moved, len(all_folders), origin_map)

def classify_bookmark_roots(roots: dict[str, BookmarkFolder], config: AIConfig, *, progress_callback: Callable[[int, int, str], None] | None = None, post_fn: Callable[..., Any] = requests.post) -> ClassificationResult:
    config.validate()
    records = [(rn, i, {"id": gid, "name": p.name, "url": p.url, "current_folder": "/".join(_dir_tuple(p))}) for gid, (rn, i, p) in enumerate(((rn, i, p) for rn, rt in roots.items() for i, p in enumerate(visit(rt), start=1)), start=1)]
    total = len(records)
    if total == 0:
        return apply_ai_classification(roots, {})
    id_to_key, bsize = {r[2]["id"]: (r[0], r[1]) for r in records}, max(1, config.batch_size)
    batches = [records[i : i + bsize] for i in range(0, total, bsize)]
    if progress_callback:
        progress_callback(0, total, f"正在调用 {config.model} 分类第 1-{len(batches[0])} / {total} 条书签…")
    first_map = _classify_batch(config, [r[2] for r in batches[0]], [], post_fn=post_fn)
    assignments = {id_to_key[gid]: ft for gid, ft in first_map.items()}
    if len(batches) > 1:
        seed, remaining, done, lock = list(dict.fromkeys("/".join(ft) for ft in first_map.values() if ft)), batches[1:], len(batches[0]), threading.Lock()
        def _run(chunk: list[tuple[str, int, dict[str, Any]]]) -> dict[int, tuple[str, ...]]:
            nonlocal done
            res = _classify_batch(config, [r[2] for r in chunk], seed, post_fn=post_fn)
            if progress_callback:
                with lock:
                    done = min(done + len(chunk), total)
                    progress_callback(done, total, f"正在调用 {config.model} 分类 ({done}/{total})…")
            return res
        with ThreadPoolExecutor(max_workers=min(4, len(remaining))) as pool:
            for bmap in pool.map(_run, remaining):
                assignments.update({id_to_key[gid]: ft for gid, ft in bmap.items()})
    if progress_callback:
        progress_callback(total, total, "正在重建书签目录树…")
    return apply_ai_classification(roots, assignments)
