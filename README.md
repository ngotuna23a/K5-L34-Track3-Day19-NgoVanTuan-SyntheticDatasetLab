# LAB 19 · Dataset tính tiền đơn hàng giả

**Nhóm cá nhân:** NgoVanTuan · L3A. Đã hoàn thành environment, verifier và dataset từ API thật.

## Task và luật tính

Model nhận các mặt hàng (số lượng, đơn giá), chính sách giảm giá và phí ship;
trả duy nhất `{"answer": <integer không âm>}` theo VND.

Tổng hàng = tổng `số lượng × đơn giá`. Giảm phần trăm nếu tổng hàng **>= ngưỡng giảm giá**;
làm tròn **tiền giảm** đến VND gần nhất, đúng 0.5 thì lên. Miễn ship khi tiền hàng
**sau giảm giá >= ngưỡng miễn ship**. Tổng phải trả = tiền hàng sau giảm giá + phí ship thực tế.

Ba mức: `easy` (tổng hàng + ship), `medium` (thêm giảm phần trăm),
`hard` (thêm ngưỡng giảm giá và miễn ship).
`--price-divisor` điều chỉnh độ lớn số tiền: chia nguyên đơn giá, ship và ngưỡng;
đơn giá tối thiểu 1 VND. Input sau biến đổi và hệ số đều được lưu để tái kiểm chứng.

## Environment và verifier

- [environment.py](environment.py): `OrderEnvironment.reset(seed, level)` trả task và prompt,
  không kèm đáp án chuẩn. Cùng seed và level tạo cùng task trên runtime đã kiểm thử.
- Action là raw JSON output. `step(action)` kết thúc episode, ghi trajectory,
  trả `verdict`, `reason`, `reward` (PASS=1, FAIL=0), `done`. Reset để thử lượt khác.
- [verifier.py](verifier.py): parse toàn bộ JSON, yêu cầu đúng một field `answer`,
  integer không âm; so với đáp án chuẩn tính bằng số nguyên. Field trùng, field thừa,
  nhiều đáp án, Markdown, boolean, float, NaN và output trên 4096 ký tự đều FAIL.
  Exception khi parse không được tính PASS. Chỉ truyền prompt/task cho model,
  không truyền hàm tham chiếu hoặc toàn bộ source code.

## Kết quả model và dataset

Model: `claude-haiku-4-5-20251001`, Anthropic trực tiếp; không bật tool/cache,
không truyền đáp án chuẩn. Mỗi đề chạy 3 lượt độc lập. Log/cấu hình/số liệu gốc nằm trong từng thư mục:

| Run trong `data/` | Task / seed | Cấu hình | Response | PASS | FAIL | Chi phí USD* |
|---|---|---|---:|---:|---:|---:|
| `pilot` | hard / 0–9 | thinking tắt, max 128 | 30 | 0 | 30 | 0.014788 |
| `pilot_easy_json` | easy / 0–9 | JSON schema, thinking tắt, max 128 | 30 | 0 | 30 | 0.016398 |
| `pilot_thinking` | hard / 0–2 | JSON schema, thinking budget 1024, max 1536 | 9 | 9 | 0 | 0.022640 |
| `calibration_small` | easy / 0–2 | chia tiền 1000, JSON schema, thinking tắt, max 128 | 9 | 2 | 7 | 0.004825 |

Tổng **78 response: 11 PASS, 67 FAIL** (25 `invalid_json`, 42 `wrong_answer`).
Usage: **37281 input + 4274 output tokens**; tổng chi phí theo usage **$0.058651**.
Một lỗi mạng ban đầu đã được retry thành công và giữ trong raw log; không còn lỗi API chưa xử lý.
*Chi phí ước tính theo giá đã lưu trong `run.json`, không phải hóa đơn; lỗi mạng có thể không trả usage.

Dataset nộp: [4 prompt PASS khác nhau](data/final/accepted.jsonl),
[63 output FAIL khác nhau](data/final/rejected.jsonl), [thống kê và provenance](data/final/summary.json).
PASS giữ output đầu tiên cho mỗi prompt; FAIL loại trùng `(prompt, output)`.
Log nguồn vẫn giữ đủ 78 response; từng mẫu tổng hợp ghi run và cấu hình sinh, không sửa output.

Đợt `calibration_small` đạt **2/9 PASS (22.22%)**, có **1 task vừa PASS vừa FAIL**:
seed 2 trả `116` (PASS), `110` (FAIL), `116` (PASS), đáp án chuẩn là 116.

## Kiểm chứng

Python 3.10+, không cần cài dependency; đã chạy Python 3.13.9 trên Windows.
Các lệnh dưới chấm lại offline, không cần key và không gọi API:

```powershell
python build_dataset.py --runs data/pilot data/pilot_easy_json data/pilot_thinking data/calibration_small
python -m unittest discover -s tests -v
```

**53 tests PASS**: toán/verifier, 30 task tham chiếu, API fixture, resume, đọc `.env`,
JSON/thinking, điều chỉnh số tiền, LF/CRLF và tổng hợp/loại trùng. Đáp án 10 task hard đã khớp khi đối chiếu bằng `Decimal`.
Sinh lượt mới bằng model: xem [RUN.md](RUN.md); API key trong `.env` được loại khỏi Git.

## Thử lừa và giới hạn

Trong [tests/test_verifier.py](tests/test_verifier.py), đơn 100000 VND giảm 10%,
miễn ship từ 90000 VND có đáp án 90000. `{"answer": 90000}` PASS;
văn bản chỉ chứa số đúng, hai JSON liên tiếp, field trùng theo cả hai thứ tự,
string/float thay integer và boolean đều FAIL. Chưa tìm thấy ca lách trong các mẫu đã thử;
không khẳng định verifier không còn lỗi.

Verifier chỉ xác nhận đáp số/format, không xác nhận suy luận. Chưa có thuế hay nhiều voucher.
Dataset PASS sau loại trùng chỉ có **4 prompt**, độ phủ còn nhỏ. Đợt có PASS/FAIL xen kẽ chỉ gồm 3 đề,
không đủ để kết luận pass rate trên quần thể. Số tiền nhỏ là giả lập, không đại diện giá thị trường.
Các đợt đổi cả task hoặc JSON/thinking nên không dùng tỷ lệ gộp để kết luận năng lực model hay tác động riêng của thinking.
API fixture trong tests chỉ ghi thư mục tạm; số liệu bảng trên lấy từ response thật.

Có dùng AI coding assistant (Codex) hỗ trợ lập kế hoạch, triển khai và kiểm thử code hai phần.
Thông tin đóng góp: [TEAM.md](TEAM.md). Yêu cầu gốc: [guide offline](guide/index.html)
và [RUBRIC.md](RUBRIC.md). Bộ nộp cuối gồm code, dataset và README.
