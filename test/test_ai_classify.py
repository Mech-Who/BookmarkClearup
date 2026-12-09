import json
from pathlib import Path

import pytest

from src.ai_classify import (
    AIConfig,
    apply_ai_classification,
    check_ai_connection,
    classify_bookmark_roots,
    fetch_available_models,
    load_ai_config,
    sanitize_folder_path,
    save_ai_config,
)
from src.bookmark_io import load_chromium_file
from src.cli import _load_input, _write_one
from src.functional import _dir_tuple, visit


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict | str):
        self.status_code = status_code
        self._payload = payload
        self.text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)

    def json(self):
        if isinstance(self._payload, str):
            raise ValueError("not json")
        return self._payload


def _sample_chromium_file(path: Path) -> Path:
    doc = {
        "checksum": "abc",
        "version": 1,
        "roots": {
            "bookmark_bar": {
                "type": "folder",
                "name": "Bookmarks bar",
                "id": "1",
                "date_added": "100",
                "date_last_used": "0",
                "date_modified": "100",
                "children": [
                    {"type": "url", "name": "GitHub", "url": "https://github.com/org", "id": "2", "date_added": "101", "date_last_used": "201"},
                    {"type": "url", "name": "Python Docs", "url": "https://docs.python.org/3/", "id": "3", "date_added": "102", "date_last_used": "202"},
                    {
                        "type": "folder",
                        "name": "Misc",
                        "id": "4",
                        "date_added": "103",
                        "date_last_used": "0",
                        "date_modified": "103",
                        "children": [
                            {"type": "url", "name": "Bilibili", "url": "https://www.bilibili.com/", "id": "5", "date_added": "104", "date_last_used": "204"},
                        ],
                    },
                ],
            }
        },
    }
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def test_ai_config_save_and_load_roundtrip(repo_temp_dir):
    cfg_path = repo_temp_dir / "ai_config.json"
    cfg = AIConfig(
        base_url="https://api.deepseek.com/v1",
        api_key="sk-test-123",
        model="deepseek-chat",
        batch_size=30,
        custom_prompt="按工作和生活分类",
        preset="deepseek",
    )
    save_ai_config(cfg, cfg_path)
    loaded = load_ai_config(cfg_path)
    assert loaded == cfg
    assert loaded.normalized_endpoint() == "https://api.deepseek.com/v1/chat/completions"


def test_sanitize_folder_path_strips_unsafe_segments():
    assert sanitize_folder_path(" /开发/../前端\\文档/ ") == ("开发", "前端", "文档")
    assert sanitize_folder_path("") == ()
    assert sanitize_folder_path("///") == ()


def test_classify_preserves_all_bookmarks_urls_and_handles_missing_and_invalid_ids(repo_temp_dir):
    src = _sample_chromium_file(repo_temp_dir / "Bookmarks")
    _, roots = load_chromium_file(src)
    orig_urls = [p.url for p in visit(roots["bookmark_bar"])]

    # Model returns markdown-fenced JSON, omits id=3 (should keep original folder), includes bogus id=999 & duplicate id=1
    model_reply = """```json
    {"items": [
      {"id": 1, "folder": "开发/代码托管"},
      {"id": 1, "folder": "重复项应忽略"},
      {"id": 3, "folder": "娱乐/视频"},
      {"id": 999, "folder": "不存在的书签"}
    ]}
    ```"""

    def fake_post(url, headers, json, timeout):
        assert url == "https://api.openai.com/v1/chat/completions"
        assert headers["Authorization"] == "Bearer sk-key"
        return _FakeResponse(200, {"choices": [{"message": {"content": model_reply}}]})

    cfg = AIConfig(api_key="sk-key", model="gpt-4o-mini", batch_size=50)
    result = classify_bookmark_roots(roots, cfg, post_fn=fake_post)

    pages = list(visit(result.roots["bookmark_bar"]))
    assert result.total_bookmarks == 3
    assert sorted(p.url for p in pages) == sorted(orig_urls)

    by_url = {p.url: _dir_tuple(p) for p in pages}
    assert by_url["https://github.com/org"] == ("开发", "代码托管")
    # id=2 (Python Docs) was omitted by model -> preserved in original root ()
    assert by_url["https://docs.python.org/3/"] == ()
    assert by_url["https://www.bilibili.com/"] == ("娱乐", "视频")


def test_classify_batches_and_forwards_existing_folders_and_fallbacks_on_400(repo_temp_dir):
    src = _sample_chromium_file(repo_temp_dir / "Bookmarks")
    _, roots = load_chromium_file(src)
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append(json)
        # First call rejects response_format with 400 to verify automatic fallback
        if len(calls) == 1 and "response_format" in json:
            return _FakeResponse(400, "response_format not supported")
        user_msg = __import__("json").loads(json["messages"][1]["content"])
        items = [{"id": b["id"], "folder": "开发"} for b in user_msg["bookmarks"]]
        return _FakeResponse(200, {"choices": [{"message": {"content": __import__("json").dumps({"items": items})}}]})

    cfg = AIConfig(base_url="http://localhost:11434/v1", api_key="", model="qwen2.5:7b", batch_size=2)
    result = classify_bookmark_roots(roots, cfg, post_fn=fake_post)

    assert result.total_bookmarks == 3
    # Call 1 (400) + Call 2 (batch 1 retry) + Call 3 (batch 2)
    assert len(calls) == 3
    assert "response_format" not in calls[1]
    batch2_payload = json.loads(calls[2]["messages"][1]["content"])
    assert "开发" in batch2_payload.get("existing_folders", [])


def test_check_ai_connection_works():
    def fake_post(url, headers, json, timeout):
        return _FakeResponse(200, {"choices": [{"message": {"content": "OK"}}]})

    assert check_ai_connection(AIConfig(model="gpt-4o-mini"), post_fn=fake_post) == "OK"


def test_anthropic_claude_api_classification(repo_temp_dir):
    src = _sample_chromium_file(repo_temp_dir / "Bookmarks")
    _, roots = load_chromium_file(src)
    captured = {}

    def fake_post(url, headers, json, timeout):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        reply = __import__("json").dumps({
            "items": [
                {"id": 1, "folder": "开发/代码"},
                {"id": 2, "folder": "学习/Python"},
                {"id": 3, "folder": "娱乐/视频"},
            ]
        })
        return _FakeResponse(200, {"content": [{"type": "text", "text": reply}]})

    cfg = AIConfig(
        base_url="http://127.0.0.1:4000",
        api_key="sk-claude-test",
        model="claude-sonnet-4-5",
        api_format="anthropic",
        preset="claude",
    )
    res = classify_bookmark_roots(roots, cfg, post_fn=fake_post)

    assert captured["url"] == "http://127.0.0.1:4000/v1/messages"
    assert captured["headers"]["x-api-key"] == "sk-claude-test"
    assert captured["headers"]["anthropic-version"] == "2023-06-01"
    assert "system" in captured["json"]
    assert res.total_bookmarks == 3
    assert {p.url: _dir_tuple(p) for p in visit(res.roots["bookmark_bar"])}["https://github.com/org"] == ("开发", "代码")


def test_gemini_api_classification_and_400_fallback(repo_temp_dir):
    src = _sample_chromium_file(repo_temp_dir / "Bookmarks")
    _, roots = load_chromium_file(src)
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append((url, headers, json))
        if len(calls) == 1 and "responseMimeType" in json.get("generationConfig", {}):
            return _FakeResponse(400, "responseMimeType unsupported")
        reply = __import__("json").dumps({
            "items": [
                {"id": 1, "folder": "Dev"},
                {"id": 2, "folder": "Docs"},
                {"id": 3, "folder": "Media"},
            ]
        })
        return _FakeResponse(200, {"candidates": [{"content": {"parts": [{"text": reply}]}}]})

    cfg = AIConfig(
        base_url="https://generativelanguage.googleapis.com/v1beta",
        api_key="AIza-test",
        model="gemini-2.5-flash",
        api_format="gemini",
        preset="gemini",
    )
    res = classify_bookmark_roots(roots, cfg, post_fn=fake_post)

    assert len(calls) == 2
    assert calls[0][0] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    assert calls[0][1]["x-goog-api-key"] == "AIza-test"
    assert "responseMimeType" not in calls[1][2]["generationConfig"]
    assert res.total_bookmarks == 3
    assert {p.url: _dir_tuple(p) for p in visit(res.roots["bookmark_bar"])}["https://docs.python.org/3/"] == ("Docs",)


def test_save_and_overwrite_classified_bookmark_file(repo_temp_dir):
    src = _sample_chromium_file(repo_temp_dir / "Bookmarks")
    doc = _load_input(src)
    res = apply_ai_classification(
        doc.roots,
        {
            ("bookmark_bar", 1): ("开发", "Git"),
            ("bookmark_bar", 2): ("学习", "Python"),
            ("bookmark_bar", 3): ("媒体",),
        },
    )

    # 1. Save as standalone JSON file
    exported = repo_temp_dir / "ai_classified.json"
    _write_one(exported, "json", doc, res.roots, output=True)
    assert exported.is_file()
    _, exported_roots = load_chromium_file(exported)
    assert {p.url: _dir_tuple(p) for p in visit(exported_roots["bookmark_bar"])} == {
        "https://github.com/org": ("开发", "Git"),
        "https://docs.python.org/3/": ("学习", "Python"),
        "https://www.bilibili.com/": ("媒体",),
    }

    # 2. Overwrite original file safely with automatic backup
    _, backup = _write_one(src, doc.format, doc, res.roots, output=False, in_place=True, confirm=True)
    assert backup is not None and backup.is_file()
    _, overwritten_roots = load_chromium_file(src)
    assert {p.url: _dir_tuple(p) for p in visit(overwritten_roots["bookmark_bar"])} == {
        "https://github.com/org": ("开发", "Git"),
        "https://docs.python.org/3/": ("学习", "Python"),
        "https://www.bilibili.com/": ("媒体",),
    }


def test_gemini_thought_parts_ignored_and_403_hint(repo_temp_dir):
    src = _sample_chromium_file(repo_temp_dir / "Bookmarks")
    _, roots = load_chromium_file(src)
    reply = json.dumps({"items": [{"id": 1, "folder": "Dev"}, {"id": 2, "folder": "Docs"}, {"id": 3, "folder": "Media"}]})

    def fake_thought_post(url, headers, json, timeout):
        return _FakeResponse(200, {"candidates": [{"content": {"parts": [{"thought": True, "text": "{ignore me}"}, {"text": reply}]}}]})

    cfg = AIConfig(base_url="http://127.0.0.1:5261", api_key="sk-test", model="gemini-3.7-flash", api_format="gemini", preset="gemini")
    res = classify_bookmark_roots(roots, cfg, post_fn=fake_thought_post)
    assert res.total_bookmarks == 3

    def fake_403_post(url, headers, json, timeout):
        return _FakeResponse(403, '{"code":"logical_model_not_allowed","error":"permission denied"}')

    with pytest.raises(RuntimeError, match="无权限或不可用"):
        check_ai_connection(cfg, post_fn=fake_403_post)


def test_fetch_available_models_filters_by_protocol():
    payload = {
        "data": [
            {"id": "gemini-3.7-flash", "endpoints": ["gemini-generate-content"]},
            {"id": "deepseek-flash", "endpoints": ["openai-chat-completions", "anthropic-messages"]},
            {"id": "gpt-image-2", "endpoints": ["openai-images"]},
        ]
    }
    captured = {}

    def fake_get(url, headers, timeout):
        captured["url"] = url
        captured["headers"] = headers
        return _FakeResponse(200, payload)

    gem_cfg = AIConfig(base_url="http://127.0.0.1:5261", api_key="sk-test", model="gemini-3.7-flash", api_format="gemini")
    assert fetch_available_models(gem_cfg, get_fn=fake_get) == ["gemini-3.7-flash"]
    assert captured["url"] == "http://127.0.0.1:5261/v1beta/models"
    assert captured["headers"]["x-goog-api-key"] == "sk-test"

    oai_cfg = AIConfig(base_url="http://127.0.0.1:5261", api_key="sk-test", model="deepseek-flash", api_format="openai")
    assert fetch_available_models(oai_cfg, get_fn=fake_get) == ["deepseek-flash"]
    assert captured["url"] == "http://127.0.0.1:5261/v1/models"
    assert captured["headers"]["Authorization"] == "Bearer sk-test"
