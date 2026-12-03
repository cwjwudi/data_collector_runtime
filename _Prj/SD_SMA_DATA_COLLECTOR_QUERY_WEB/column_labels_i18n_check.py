"""Query Web 多语言列配置与表头统一关联自检。"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parent
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.config_manager import (  # noqa: E402
    ConfigManager,
    UnifiedConfigStore,
    build_display_columns,
    normalize_column_label_entry,
)
from app.models import HistoryQueryResponse, QueryTableColumnConfig  # noqa: E402


def check_column_label_normalization() -> None:
    legacy = normalize_column_label_entry("temp_pv", {"label_en": "Temperature", "label_zh": "温度"})
    assert legacy["label_en"] == "Temperature"
    assert legacy["label_zh"] == "温度"
    assert legacy["labels"] == {"zh-CN": "温度", "en": "Temperature"}

    multilingual = normalize_column_label_entry(
        "temp_pv",
        {
            "label_en": "Temperature",
            "label_zh": "温度",
            "labels": {"zh": "温度", "en-US": "Temperature", "ja": "温度(JP)", "de": "Temperatur"},
        },
    )
    assert multilingual["labels"]["zh-CN"] == "温度"
    assert multilingual["labels"]["en"] == "Temperature"
    assert multilingual["labels"]["ja"] == "温度(JP)"
    assert multilingual["labels"]["de"] == "Temperatur"

    display = build_display_columns(["temp_pv", "raw_col"], {"temp_pv": multilingual})
    assert len(display) == 2
    assert display[0]["labels"]["ja"] == "温度(JP)"
    assert display[1]["labels"] == {"zh-CN": "raw_col", "en": "raw_col"}

    model_col = QueryTableColumnConfig(
        name="temp_pv",
        label_en="Temperature",
        label_zh="温度",
        labels={"zh-CN": "温度", "en": "Temperature", "ja": "温度(JP)"},
    )
    assert model_col.labels["ja"] == "温度(JP)"

    resp = HistoryQueryResponse(
        total=1,
        page=1,
        page_size=10,
        columns=["temp_pv"],
        rows=[{"temp_pv": 25.5}],
        display_columns=display[:1],
    )
    assert resp.display_columns[0]["labels"]["de"] == "Temperatur"


def check_config_manager_roundtrip() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        manager = ConfigManager(UnifiedConfigStore(Path(tmp)))
        manager.update_query_group_config(
            view_name="table",
            group="sensor_group",
            time_field="collection_time",
            batch_field="",
            sort_by="collection_time",
            sort_dir="desc",
            page_size=20,
            columns=[
                {
                    "name": "collection_time",
                    "label_en": "Collection Time",
                    "label_zh": "采集时间",
                    "labels": {
                        "zh-CN": "采集时间",
                        "en": "Collection Time",
                        "ja": "収集時刻",
                    },
                }
            ],
            baseline_table="sensor_group_2026",
        )

        group_cfg = manager.get_query_group_config("table", "sensor_group", "sensor_group_2026")
        assert len(group_cfg["columns"]) == 1
        col = group_cfg["columns"][0]
        assert col["label_zh"] == "采集时间"
        assert col["label_en"] == "Collection Time"
        assert col["labels"]["ja"] == "収集時刻"

        resolved = manager.resolve_query_view("table", group="sensor_group")
        assert resolved["column_labels"]["collection_time"]["labels"]["ja"] == "収集時刻"


def check_frontend_wiring() -> None:
    static_dir = SERVICE_ROOT / "app" / "static"
    query_html = (static_dir / "query.html").read_text(encoding="utf-8")
    assert 'id="labelLang"' not in query_html, "query.html 应移除独立的 #labelLang 下拉框"

    query_js = (static_dir / "query.js").read_text(encoding="utf-8")
    assert "resolveColumnLabel" in query_js, "query.js 应调用 SdI18n.resolveColumnLabel"
    assert "getElementById('labelLang')" not in query_js, "query.js 不应再引用 #labelLang"

    specialized_js = (static_dir / "specialized_query.js").read_text(encoding="utf-8")
    assert "resolveColumnLabel" in specialized_js, "specialized_query.js 应调用 SdI18n.resolveColumnLabel"
    assert "(${meta.label_en" not in specialized_js, "specialized_query.js 不应硬编码括号拼接中英文"

    config_html = (static_dir / "config.html").read_text(encoding="utf-8")
    assert 'id="addLabelLangSelect"' in config_html
    assert 'id="btnAddLabelLang"' in config_html

    config_js = (static_dir / "config.js").read_text(encoding="utf-8")
    assert "addLabelLanguageColumn" in config_js
    assert "removeLabelLanguageColumn" in config_js
    assert "resolveColumnLabel" in config_js


def main() -> int:
    check_column_label_normalization()
    check_config_manager_roundtrip()
    check_frontend_wiring()
    print("column_labels_i18n_check: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
