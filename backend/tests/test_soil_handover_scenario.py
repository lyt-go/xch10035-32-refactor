"""土检取样交接 × 施肥方案实际采用 —— S44/S45 完整业务场景测试。

覆盖任务叙述的全部关键不变量：
1. 日常样本查询与原 CSV 导出的字段/表头/成功响应保持原样，换行单元格不丢内容；
2. 一份交接 CSV 含同根区 S44、S45，S44 原回执（2.7%）已存档且不再变动；
3. 实验室更正 S45 有机质 → 土检签收；冻结的交接 CSV 摘要仍为旧值 1.6%；
4. 两个班并发提交未签领的 S45，只有一个有效领用回执，且按更正后 2.4% 核销；
5. 施肥方案“确认效果”原语义不变（→效果良好），并标记实际采用样本与有效结论；
6. 重新接手可见更正条目与原领取结果；已有领用的样本不再发给后来者；
7. 土检员可经回执核对哪个班胜出、查看哪次更正，并回原登记核对 S44 一致。
"""
from __future__ import annotations

import csv
import io
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    """每个测试独立临时库 + 重新导入 app，确保种子场景干净。"""
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    old_db = os.environ.get("WORKBENCH_DB")
    os.environ["WORKBENCH_DB"] = path
    for mod in list(sys.modules):
        if mod.startswith("app"):
            del sys.modules[mod]
    from app.main import app

    test_client = TestClient(app)
    yield test_client
    if old_db is not None:
        os.environ["WORKBENCH_DB"] = old_db
    else:
        os.environ.pop("WORKBENCH_DB", None)
    try:
        os.unlink(path)
    except OSError:
        pass


HANDOVER = "HO-S44-S45"
S44_OM = "2.7%"
S45_OLD_OM = "1.6%"
S45_NEW_OM = "2.4%"


def parse_csv(response):
    text = response.content.decode("utf-8-sig")
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    header, data = rows[0], rows[1:]
    return header, data, list(csv.DictReader(io.StringIO(text)))


def get_handover(client, hid=HANDOVER):
    resp = client.get(f"/api/soil-handovers/{hid}")
    assert resp.status_code == 200, resp.text
    return resp.json()


def download_handover_csv(client, hid=HANDOVER):
    resp = client.get(f"/api/soil_test/handovers/{hid}/csv")
    assert resp.status_code == 200, resp.text
    assert "text/csv" in resp.headers.get("content-type", "")
    assert resp.content.startswith(b"\xef\xbb\xbf")
    return resp


# ============================================================
# 1. 原有查询/导出契约保持原样
# ============================================================

class TestOriginalContractPreserved:
    def test_daily_soil_list_fields_unchanged(self, client):
        resp = client.get("/api/soil_test", params={"检测编号": "S44"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        row = data["items"][0]
        assert row["检测编号"] == "S44"
        assert row["有机质含量"] == S44_OM
        assert row["古树编号"] == "TREE-0002"
        # 原有成功响应结构不变
        assert set(data) >= {"items", "total", "page", "size"}

    def test_daily_export_header_and_fields_unchanged(self, client):
        resp = client.get("/api/soil_test/export")
        assert resp.status_code == 200
        assert "text/csv" in resp.headers.get("content-type", "")
        header, rows, _ = parse_csv(resp)
        assert header == [
            "id", "检测编号", "古树编号", "有机质含量", "pH值",
            "速效氮", "速效磷", "检测人", "检测日期", "status",
        ]
        codes = {row[1] for row in rows}
        assert "S44" in codes and "S45" in codes

    def test_generic_export_preserves_newline_cell(self, client):
        """日常导出中某格带换行时，csv 引号机制必须原样保留单元格内容。"""
        resp = client.post("/api/soil_test", json={"values": {
            "检测编号": "S-NL", "古树编号": "TREE-0002",
            "有机质含量": "3.1%", "pH值": "6.5", "速效氮": "70mg/kg",
            "速效磷": "20mg/kg", "检测人": "赵养护\n（土检员）", "检测日期": "2026-12-08",
        }})
        assert resp.json()["ok"] is True
        export = client.get("/api/soil_test/export")
        _, _, dicts = parse_csv(export)
        row = next(r for r in dicts if r["检测编号"] == "S-NL")
        assert row["检测人"] == "赵养护\n（土检员）"

    def test_existing_module_actions_still_work(self, client):
        resp = client.post("/api/soil_test/1/actions", json={"action": "标记不足"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["entry"]["status"] == "养分不足"


# ============================================================
# 2. 初始交接 CSV 与 S44 原回执
# ============================================================

class TestInitialHandover:
    def test_handover_detail_shows_scope_and_s44_receipt(self, client):
        ho = get_handover(client)
        assert ho["id"] == HANDOVER
        assert ho["root_zone"] == "RZ-T2-E"
        codes = [s["sample_code"] for s in ho["samples"]]
        assert codes == ["S44", "S45"]
        # S44 已有有效回执，不在余项里；S45 是剩余样本
        remaining = [s["sample_code"] for s in ho["remaining_samples"]]
        assert remaining == ["S45"]
        assert ho["adopted_sample_codes"] == ["S44"]
        receipts = ho["receipts"]
        assert len(receipts) == 1
        rc44 = receipts[0]
        assert rc44["receipt_id"] == "RC-S44-01"
        assert rc44["sample_code"] == "S44"
        assert rc44["status"] == "有效"
        assert rc44["conclusion"] == S44_OM
        assert rc44["shift"] == "一班"

    def test_handover_csv_keeps_old_header_newline_cell_and_s44(self, client):
        resp = download_handover_csv(client)
        header, rows, dicts = parse_csv(resp)
        # 旧表头保留土壤检测原字段名
        for col in ["检测编号", "古树编号", "有机质含量", "pH值", "速效氮", "速效磷", "检测人", "检测日期"]:
            assert col in header
        by_code = {r["样本编号"] if "样本编号" in r else r["检测编号"]: r for r in dicts}
        s44 = next(r for r in dicts if r["检测编号"] == "S44")
        s45 = next(r for r in dicts if r["检测编号"] == "S45")
        # 换行单元格内容完整保留
        assert "\n" in s44["采样说明"]
        assert s44["采样说明"] == "根区东侧采样点\n距主干1.2m，深度20cm"
        assert s45["采样说明"] == "根区东侧采样点\n距主干1.8m，深度20cm"
        # 冻结摘要：S44 原含量与原回执；S45 仍为旧浓度 1.6%
        assert s44["有机质含量"] == S44_OM
        assert s44["回执编号"] == "RC-S44-01"
        assert s45["有机质含量"] == S45_OLD_OM
        assert s45["回执编号"] == ""

    def test_s44_registration_and_receipt_consistent(self, client):
        row = client.get("/api/soil_test/44").json()
        assert row["检测编号"] == "S44"
        assert row["有机质含量"] == S44_OM  # S44 不被更正
        records = row["领用记录"]
        assert any(r["回执编号"] == "RC-S44-01" and r["结论依据"] == S44_OM for r in records)

    def test_alias_paths_all_serve_handover(self, client):
        assert client.get("/api/soil-handovers").json()["total"] == 1
        assert client.get("/api/soil_handovers").json()["handovers"][0]["id"] == HANDOVER
        assert client.get("/api/handovers").json()["items"][0]["id"] == HANDOVER
        assert client.get(f"/api/soil-handovers/{HANDOVER}/receipts").json()["total"] == 1


# ============================================================
# 3. S45 更正 + 土检签收；CSV 摘要不同步
# ============================================================

class TestCorrectionAndSignOff:
    def test_correct_then_sign_csv_remains_stale(self, client):
        # 实验室更正 S45 有机质
        resp = client.post("/api/soil_test/45/correction", json={
            "有机质含量": S45_NEW_OM,
            "reason": "换班复核：复测有机质为 2.4%",
            "corrected_by": "实验室",
        })
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True, body
        cid = body["correction"]["correction_id"]
        assert cid == "COR-S45-01"
        assert body["correction"]["old_value"] == S45_OLD_OM
        assert body["correction"]["new_value"] == S45_NEW_OM
        assert body["correction"]["sign_status"] == "待签收"
        # 原登记已更新并留痕
        s45 = client.get("/api/soil_test/45").json()
        assert s45["有机质含量"] == S45_NEW_OM
        assert s45["更正记录"][-1]["correction_id"] == cid

        # 更正后、签收前：冻结 CSV 仍是旧浓度
        csv_before_sign = download_handover_csv(client)
        _, _, dicts = parse_csv(csv_before_sign)
        s45_csv = next(r for r in dicts if r["检测编号"] == "S45")
        assert s45_csv["有机质含量"] == S45_OLD_OM

        # 土检侧正式签收
        sign = client.post(f"/api/soil-corrections/{cid}/sign", json={"签收人": "赵养护"})
        assert sign.json()["ok"] is True, sign.text
        assert sign.json()["correction"]["sign_status"] == "已签收"
        assert sign.json()["correction"]["signed_by"] == "赵养护"

        # 交接详情能看到被更正条目与当前有效结论
        ho = get_handover(client)
        corrected = ho["corrected_entries"]
        assert len(corrected) == 1
        assert corrected[0]["correction_id"] == cid
        assert corrected[0]["old_value"] == S45_OLD_OM
        assert corrected[0]["new_value"] == S45_NEW_OM
        assert corrected[0]["sign_status"] == "已签收"
        remaining = {s["sample_code"]: s for s in ho["remaining_samples"]}
        assert remaining["S45"]["current_conclusion"] == S45_NEW_OM
        assert remaining["S45"]["correction_signed"] is True

        # CSV 交接摘要仍未同步：旧表头、换行、旧浓度原样
        csv_after_sign = download_handover_csv(client)
        header, _, dicts2 = parse_csv(csv_after_sign)
        assert header[0] == "交接编号"
        s45_csv2 = next(r for r in dicts2 if r["检测编号"] == "S45")
        assert s45_csv2["有机质含量"] == S45_OLD_OM
        assert s45_csv2["采样说明"] == "根区东侧采样点\n距主干1.8m，深度20cm"

        # 签收幂等
        again = client.post(f"/api/soil-corrections/{cid}/sign", json={})
        assert again.json()["ok"] is True


# ============================================================
# 4. 两班并发抢领 S45：只有一个有效结果，按新结论核销
# ============================================================

def _concurrent_two_shifts(client, url, payloads):
    app = client.app

    def fire(payload):
        from fastapi.testclient import TestClient as TC
        with TC(app) as tc:
            return tc.post(url, json=payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(fire, p) for p in payloads]
        return [f.result() for f in futures]


class TestConcurrentClaims:
    def _prepare_corrected_s45(self, client):
        r = client.post("/api/soil_test/45/correction", json={
            "有机质含量": S45_NEW_OM, "reason": "实验室复核",
        }).json()
        cid = r["correction"]["correction_id"]
        client.post(f"/api/soil-corrections/{cid}/sign", json={"签收人": "赵养护"})
        return cid

    def test_two_shifts_concurrent_claim_only_one_valid(self, client):
        self._prepare_corrected_s45(client)
        # 两个班手里都是“旧余项”（CSV 旧浓度 1.6%），同时提交 S45
        payload_a = {
            "shift": "一班", "operator": "一班-吴师傅",
            "sample_code": "S45", "有机质含量": S45_OLD_OM, "quantity": "25kg",
        }
        payload_b = {
            "shift": "二班", "operator": "二班-郑师傅",
            "sample_code": "S45", "有机质含量": S45_OLD_OM, "quantity": "25kg",
        }
        responses = _concurrent_two_shifts(
            client, f"/api/soil_test/handovers/{HANDOVER}/claim", [payload_a, payload_b]
        )
        bodies = [r.json() for r in responses]
        oks = [b for b in bodies if b.get("ok")]
        fails = [b for b in bodies if not b.get("ok")]
        assert len(oks) == 1, f"应只有一个有效领用，实际成功 {len(oks)}：{bodies}"
        assert len(fails) == 1
        assert "冲突" in fails[0]["message"]
        assert "S45" in fails[0]["message"]

        ho = get_handover(client)
        s45_receipts = [r for r in ho["receipts"] if r["sample_code"] == "S45" and r["status"] == "有效"]
        assert len(s45_receipts) == 1, "S45 只能有一个有效领用回执"
        winner = s45_receipts[0]
        # 按已签收的新有机质结论办理，旧浓度只作为 stale_basis 留痕，不用于核销
        assert winner["conclusion"] == S45_NEW_OM
        assert winner["有效结论"] == S45_NEW_OM
        assert winner["correction_id"] == "COR-S45-01"
        assert winner["stale_basis"] == S45_OLD_OM
        assert winner["shift"] in {"一班", "二班"}

        # S44 原回执原含量不变
        rc44 = next(r for r in ho["receipts"] if r["receipt_id"] == "RC-S44-01")
        assert rc44["conclusion"] == S44_OM
        assert rc44["shift"] == "一班"

    def test_concurrent_adoption_via_fertilizer_confirm_effect(self, client):
        self._prepare_corrected_s45(client)
        url = "/api/fertilizer_plan/4/actions"
        payload_a = {
            "action": "确认效果", "handover_id": HANDOVER,
            "samples": [{"code": "S45", "quantity": "30kg", "conclusion": S45_OLD_OM}],
            "shift": "一班", "operator": "秦施肥",
        }
        payload_b = {
            "action": "确认效果", "handover_id": HANDOVER,
            "sample_codes": ["S45"], "shift": "二班", "operator": "秦施肥",
        }
        responses = _concurrent_two_shifts(client, url, [payload_a, payload_b])
        bodies = [r.json() for r in responses]
        oks = [b for b in bodies if b.get("ok")]
        fails = [b for b in bodies if not b.get("ok")]
        assert len(oks) == 1, bodies
        # 原确认效果动作意义保持：成功的施肥记录状态为效果良好
        win_entry = oks[0]["entry"]
        assert win_entry["status"] == "效果良好"
        adopted = win_entry["采用样本"]
        s45_marks = [m for m in adopted if m["sample_code"] == "S45"]
        assert len(s45_marks) == 1
        assert s45_marks[0]["有效结论"] == S45_NEW_OM
        assert s45_marks[0]["correction_id"] == "COR-S45-01"
        assert "冲突" in fails[0]["message"]

        # 施肥方案持久化了实际采用范围
        fert = client.get("/api/fertilizer_plan/4").json()
        assert fert["status"] == "效果良好"
        assert fert["土检交接编号"] == HANDOVER
        assert any(m["sample_code"] == "S45" for m in fert["采用样本"])

        # 全交接只有 S44 原回执 + S45 一个新回执
        ho = get_handover(client)
        assert len([r for r in ho["receipts"] if r["status"] == "有效"]) == 2


# ============================================================
# 5. 从未刷新的旧交接单走施肥方案确认效果：合规一次领用
# ============================================================

class TestStaleHandoverConfirmEffect:
    def test_stale_form_grants_one_compliant_claim_at_new_conclusion(self, client):
        client.post("/api/soil_test/45/correction", json={"有机质含量": S45_NEW_OM})
        cid = client.get("/api/soil-corrections").json()["corrections"][0]["correction_id"]
        client.post(f"/api/soil-corrections/{cid}/sign", json={"签收人": "赵养护"})

        # 客户端拿着从未刷新的原交接单（旧表头 CSV 里的 1.6%）直接执行确认效果
        resp = client.post("/api/fertilizer_plan/4/actions", json={
            "action": "确认效果",
            "handover_id": HANDOVER,
            "sample_code": "S45",
            "shift": "二班",
            "operator": "秦施肥",
            "有机质含量": S45_OLD_OM,
            "quantity": "20kg",
        })
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True, body
        assert body["entry"]["status"] == "效果良好"
        mark = body["entry"]["采用样本"][-1]
        assert mark["sample_code"] == "S45"
        assert mark["有效结论"] == S45_NEW_OM  # 不按旧浓度核销

        ho = get_handover(client)
        s45 = [r for r in ho["receipts"] if r["sample_code"] == "S45"]
        assert len(s45) == 1
        assert s45[0]["conclusion"] == S45_NEW_OM
        assert s45[0]["stale_basis"] == S45_OLD_OM

        # 同一旧单再次提交（后来者/重复办理）必须被拦住，不产生第二个有效回执
        again = client.post("/api/fertilizer_plan/4/actions", json={
            "action": "确认效果", "handover_id": HANDOVER,
            "sample_code": "S45", "shift": "一班",
        })
        assert again.json()["ok"] is False
        assert "冲突" in again.json()["message"]
        ho2 = get_handover(client)
        assert len([r for r in ho2["receipts"] if r["sample_code"] == "S45" and r["status"] == "有效"]) == 1


# ============================================================
# 6. 重新接手：更正条目、原领取结果、未采用样本辨认、越界核对
# ============================================================

class TestResumeAndReconcile:
    def test_resume_view_and_latecomer_rejected(self, client):
        # 完整走一遍：更正签收 + 二班赢下 S45
        client.post("/api/soil_test/45/correction", json={"有机质含量": S45_NEW_OM})
        cid = client.get("/api/soil-corrections").json()["corrections"][0]["correction_id"]
        client.post(f"/api/soil-corrections/{cid}/sign", json={"签收人": "赵养护"})
        claim = client.post(f"/api/soil_test/handovers/{HANDOVER}/claim", json={
            "shift": "二班", "operator": "郑师傅", "sample_code": "S45",
        })
        assert claim.json()["ok"] is True, claim.text
        winner_id = claim.json()["receipt"]["receipt_id"]

        # 重新接手的土检员打开交接：能看到更正条目和两条原领取结果
        ho = get_handover(client)
        assert ho["corrected_entries"][0]["sign_status"] == "已签收"
        receipt_ids = {r["receipt_id"] for r in ho["receipts"]}
        assert {"RC-S44-01", winner_id} <= receipt_ids
        assert ho["remaining_samples"] == []  # 没有尚未采用的样本

        # 回执清单可供土检员核对哪个班还能继续
        rc_resp = client.get(f"/api/soil-handovers/{HANDOVER}/receipts").json()
        by_sample = {r["sample_code"]: r for r in rc_resp["receipts"] if r["sample_code"] == "S45"}
        assert by_sample["S45"]["shift"] == "二班"
        assert by_sample["S45"]["correction_id"] == cid

        # 后来者再领 S45 被拒，且不会把已有实际领用的样本发出去
        late = client.post(f"/api/soil-handovers/{HANDOVER}/claim", json={
            "shift": "一班", "sample_code": "S45",
        })
        assert late.json()["ok"] is False
        assert winner_id in late.json()["message"]

        # 回原登记确认：S44 含量与领用记录一致；S45 含量为更正值且有领用记录
        s44 = client.get("/api/soil_test/44").json()
        assert s44["有机质含量"] == S44_OM
        assert any(r["回执编号"] == "RC-S44-01" for r in s44["领用记录"])
        s45 = client.get("/api/soil_test/45").json()
        assert s45["有机质含量"] == S45_NEW_OM
        assert any(r["回执编号"] == winner_id for r in s45["领用记录"])

    def test_out_of_scope_sample_rejected(self, client):
        resp = client.post(f"/api/soil_test/handovers/{HANDOVER}/claim", json={
            "shift": "一班", "sample_code": "S99",
        })
        body = resp.json()
        assert body["ok"] is False
        assert "交接范围" in body["message"]

    def test_create_handover_requires_same_root_zone(self, client):
        # S44 属于 RZ-T2-E；SOIL-0001 属于 TREE-0001（无根区编号，按古树编号分组）
        resp = client.post("/api/soil-handovers", json={"sample_codes": ["S44", "SOIL-0001"]})
        assert resp.json()["ok"] is False
        assert "同一根区" in resp.json()["message"]

    def test_create_handover_idempotent_for_same_sample_set(self, client):
        resp = client.post("/api/soil-handovers", json={"sample_codes": ["S44", "S45"]})
        body = resp.json()
        assert body["ok"] is True
        assert body["handover"]["id"] == HANDOVER
        assert "已存在" in body["message"]


# ============================================================
# 7. 土壤检测模块动作接口上的更正/签收别名
# ============================================================

class TestSoilActionAlias:
    def test_correction_and_sign_via_module_actions(self, client):
        resp = client.post("/api/soil_test/45/actions", json={
            "action": "更正有机质", "有机质含量": S45_NEW_OM,
        })
        body = resp.json()
        assert body["ok"] is True, body
        assert body["entry"]["有机质含量"] == S45_NEW_OM
        cid = body["entry"]["更正记录"][-1]["correction_id"]

        sign = client.post("/api/soil_test/45/actions", json={
            "action": "签收更正", "correction_id": cid,
        })
        assert sign.json()["ok"] is True, sign.text
        assert sign.json()["entry"]["更正记录"][-1]["sign_status"] == "已签收"

    def test_unknown_handover_404(self, client):
        assert client.get("/api/soil-handovers/NO-SUCH").status_code == 404
        assert client.get("/api/soil-handovers/NO-SUCH/csv").status_code == 404


# ============================================================
# 8. 其它合理契约入口（业务编号路径 / 原导出带交接参数 / 中文动作名）
# ============================================================

class TestAlternativeContractSurfaces:
    def test_entry_lookup_by_sample_code(self, client):
        resp = client.get("/api/soil_test/S44")
        assert resp.status_code == 200
        assert resp.json()["检测编号"] == "S44"
        assert client.get("/api/soil_test/S45").json()["有机质含量"] == S45_OLD_OM

    def test_generic_export_with_handover_param_serves_frozen_csv(self, client):
        resp = client.get("/api/soil_test/export", params={"handover_id": HANDOVER})
        assert resp.status_code == 200
        header, _, dicts = parse_csv(resp)
        assert "交接编号" in header and "采样说明" in header
        s45 = next(r for r in dicts if r["检测编号"] == "S45")
        assert s45["有机质含量"] == S45_OLD_OM

    def test_correction_action_by_code_path_with_chinese_payload(self, client):
        resp = client.post("/api/soil_test/S45/actions", json={
            "action": "更正有机质",
            "有机质含量": S45_NEW_OM,
            "原因": "中文键兼容",
        })
        body = resp.json()
        assert body["ok"] is True, body
        assert body["entry"]["有机质含量"] == S45_NEW_OM
        cid = body["entry"]["更正记录"][-1]["correction_id"]
        sign = client.post("/api/soil_test/S45/actions", json={
            "action": "签收更正", "correction_id": cid,
        })
        assert sign.json()["ok"] is True

    def test_claim_accepts_chinese_keys_and_list_payload(self, client):
        client.post("/api/soil_test/45/correction", json={"有机质含量": S45_NEW_OM})
        cid = client.get("/api/soil-corrections").json()["corrections"][0]["correction_id"]
        client.post(f"/api/soil-corrections/{cid}/sign", json={"签收人": "赵养护"})
        resp = client.post(f"/api/soil_test/handovers/{HANDOVER}/claim", json={
            "班次": "二班", "领用人": "郑师傅", "用量": "20kg",
            "样本": ["S45"],
        })
        body = resp.json()
        assert body["ok"] is True, body
        assert body["receipt"]["shift"] == "二班"
        assert body["receipt"]["conclusion"] == S45_NEW_OM

    def test_dedicated_fertilizer_adopt_endpoint(self, client):
        client.post("/api/soil_test/45/correction", json={"有机质含量": S45_NEW_OM})
        cid = client.get("/api/soil-corrections").json()["corrections"][0]["correction_id"]
        client.post(f"/api/soil-corrections/{cid}/sign", json={"签收人": "赵养护"})
        resp = client.post("/api/fertilizer_plan/4/adopt", json={
            "handover_id": HANDOVER, "sample_code": "S45", "shift": "一班",
            "operator": "秦施肥", "有机质含量": S45_OLD_OM,
        })
        body = resp.json()
        assert body["ok"] is True, body
        assert body["entry"]["status"] == "效果良好"
        assert body["receipt"]["conclusion"] == S45_NEW_OM
        assert body["receipt"]["stale_basis"] == S45_OLD_OM
        assert any(m["sample_code"] == "S45" for m in body["entry"]["采用样本"])
