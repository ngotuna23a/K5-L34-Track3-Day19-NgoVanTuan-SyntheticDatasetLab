# LAB 19 · Dataset tính tiền đơn hàng giả

**NgoVanTuan · L3A · Ngô Văn Tuân · MSSV 2A202603630.** Bài nộp gồm code, dataset và báo cáo này.
**Trạng thái: hoàn thành, sẵn sàng nộp.**

## Task và luật tính

Model tính tiền đơn hàng giả, trả `{"answer": <integer không âm>}` theo VND.
Task đánh giá tính toán và tuân thủ format; dataset minh họa lọc instruction/response bằng code.
Tổng hàng = tổng `số lượng × đơn giá`; giảm phần trăm khi đủ ngưỡng trước giảm;
làm tròn **tiền giảm** HALF_UP đến VND rồi trừ; xét miễn ship trên tiền **sau giảm**;
cuối cùng cộng phí ship thực tế. Có 3 mức easy/medium/hard và hệ số chia tiền để chỉnh độ khó.
Dữ liệu đầu vào tự sinh bằng seed, không sử dụng dataset công khai.

## Environment và verifier

[environment.py](environment.py): `reset(seed, level)` tạo task/state; action là JSON output;
`step(action)` ghi trajectory, trả PASS/FAIL + lý do, reward 1/0 và kết thúc lượt.
[verifier.py](verifier.py) parse toàn bộ JSON, yêu cầu đúng field `answer` là integer không âm,
so với đáp án chuẩn bằng số nguyên. Chặn field trùng/thừa, nhiều đáp án, boolean/float/NaN,
Markdown, output quá dài; parse lỗi luôn FAIL. Model chỉ nhận đề, không nhận đáp án chuẩn.

## Kết quả model và dataset

Model `claude-haiku-4-5-20251001`, Anthropic trực tiếp, không tool/cache, 3 lượt/đề.
Mỗi thư mục dưới `data/` lưu input, prompt, config, response API gốc và kết quả chấm:

| Run trong `data/` | Task / seed | Cấu hình | Response | PASS | FAIL | Chi phí USD* |
|---|---|---|---:|---:|---:|---:|
| `pilot` | hard / 0–9 | thinking tắt, max 128 | 30 | 0 | 30 | 0.014788 |
| `pilot_easy_json` | easy / 0–9 | JSON schema, thinking tắt, max 128 | 30 | 0 | 30 | 0.016398 |
| `pilot_thinking` | hard / 0–2 | JSON schema, thinking budget 1024, max 1536 | 9 | 9 | 0 | 0.022640 |
| `calibration_small` | easy / 0–2 | chia tiền 1000, JSON schema, thinking tắt, max 128 | 9 | 2 | 7 | 0.004825 |

Tổng **78 response: 11 PASS, 67 FAIL** (25 `invalid_json`, 42 `wrong_answer`).
Usage: **37281 input + 4274 output tokens**; tổng chi phí theo usage **$0.058651**.
Một lỗi mạng đã được retry thành công, còn trong log; không có lỗi API tồn đọng.
*Chi phí theo usage và giá trong `run.json`, không phải hóa đơn; lỗi mạng có thể thiếu usage.

Dataset nộp: [4 prompt PASS khác nhau](data/final/accepted.jsonl),
[63 output FAIL khác nhau](data/final/rejected.jsonl), [thống kê và provenance](data/final/summary.json).
PASS giữ một output gốc/prompt; FAIL loại trùng `(prompt, output)`. Nguồn giữ đủ 78 response.

`calibration_small`: **2/9 PASS (22.22%)**, seed 2 có cả PASS/FAIL: `116`, `110`, `116`; đáp án 116.

## Kiểm chứng

Python 3.10+, standard library; đã chạy Python 3.13.9 trên Windows. Kiểm tra offline, không cần key:

```powershell
python build_dataset.py --runs data/pilot data/pilot_easy_json data/pilot_thinking data/calibration_small
python -m unittest discover -s tests -v
```

**53 tests PASS** từ checkout sạch, không `.env`, đã chặn mạng; dataset và cả 4 summary tái tạo khớp.
Đáp án 10 task hard khớp khi đối chiếu độc lập bằng `Decimal`. Hướng dẫn đầy đủ: [RUN.md](RUN.md).

## Thử lừa và giới hạn

Trong [tests/test_verifier.py](tests/test_verifier.py), đáp án 90000 hợp lệ được PASS;
văn bản chứa số đúng, hai JSON, field trùng, string/float/boolean đều FAIL.
Chưa tìm được ca lách trong các mẫu đã thử. Verifier chỉ kiểm đáp số/format, không kiểm suy luận.
Chỉ có 4 prompt PASS; đợt xen kẽ PASS/FAIL chỉ có 3 đề. Chưa phủ thuế/nhiều voucher;
giá giả lập nhỏ, các run khác config nên không dùng tỷ lệ gộp để suy rộng năng lực model.

Có dùng Codex hỗ trợ lập kế hoạch, code và kiểm thử. Đóng góp: [TEAM.md](TEAM.md).
Yêu cầu/chấm bài: [guide](guide/index.html), [RUBRIC.md](RUBRIC.md). API key chỉ ở `.env`, ngoài Git.
