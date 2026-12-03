# Chạy pilot Claude Haiku

Code dùng Python standard library, không cần cài dependency. API key được đọc từ `.env` cạnh `generate.py`.
Đã chạy 4 đợt thực tế; kết quả trong [README.md](README.md).
Dataset nộp nằm ở `data/final/`: 4 prompt PASS và 63 output FAIL khác nhau sau loại trùng.
Chấm và tổng hợp lại offline, không cần key:

```powershell
python build_dataset.py --runs data/pilot data/pilot_easy_json data/pilot_thinking data/calibration_small
```

Đã kiểm chứng từ bản Git archive sạch bằng Python 3.13.9, không có `.env`,
không có `ANTHROPIC_API_KEY` trong môi trường kiểm tra và đã chặn network: **53 tests PASS**;
cả 4 summary và dataset tổng hợp được tái tạo khớp, raw log không đổi.

## Sinh thêm qua API (tùy chọn)

Bài đã có dataset và kết quả thật. Các bước sau chỉ cần khi muốn gọi model thêm;
người chấm dùng các lệnh offline ở trên để tính lại số liệu.

1. Chuẩn bị API key **trực tiếp của Anthropic**, có credit và quyền gọi Haiku 4.5.
   Tạo/quản lý key trong [Claude Console](https://platform.claude.com/settings/keys).
2. Mở `.env` ở thư mục gốc repo, điền key sau dấu `=` rồi lưu:

   ```dotenv
   ANTHROPIC_API_KEY=YOUR_API_KEY
   ```

   Thay `YOUR_API_KEY` bằng key thật. File `.env` đã được loại khỏi Git.
   Khi clone repo sang máy khác, copy `.env.example` thành `.env` rồi điền key trên máy đó.
3. Mở Terminal trong thư mục repo, chạy:

   ```powershell
   python generate.py --out data/calibration_small --resume
   ```

4. Code tự lưu response và xuất thống kê. Run này đã hoàn tất nên resume không gọi lại 9 response đã có.
   Nơi nộp trong `TEAM.md` đã lấy từ remote origin; lệnh này không commit hoặc push repo.

Thứ tự đọc key: `--prompt-key` (nhập ẩn nếu được chỉ định) → environment variable
`ANTHROPIC_API_KEY` không rỗng → `.env`. Hỗ trợ giá trị không quote hoặc bọc trong single/double quotes,
comment và UTF-8 BOM trên Windows; không chạy lệnh hoặc nội suy biến trong `.env`.
Key không được ghi vào dataset/log; không gửi key qua chat.

## Chi phí dự kiến

Model cố định: `claude-haiku-4-5-20251001`; mặc định `max_tokens=128`, thinking tắt.
Thêm `--thinking` khi tạo run mới để dùng thinking budget 1024, `max_tokens=1536`.
Không gọi tools/cache. Mỗi lượt chỉ gửi prompt đơn hàng, không gửi lịch sử chat hoặc đáp án chuẩn.
`--json-output` thêm JSON schema ràng buộc format; verifier vẫn kiểm số tiền bằng code.
Nguồn API: [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs).

Giá tham chiếu ngày 03/12/2026: $1 / 1 triệu input tokens và $5 / 1 triệu output tokens.
Ví dụ **30 lượt × (1000 input + 50 output)** ≈ **$0.0375**; đây là giả định để ước lượng,
không phải số token đã đo. Với cùng input giả định và dùng hết 128 output tokens/lượt,
ước tính ≈ $0.0492. Phí nạp credit của tài khoản là khoản riêng với chi phí token của pilot.
Nguồn: [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing).
Bốn đợt đã chạy dùng 37281 input + 4274 output tokens, tổng ước tính theo usage $0.058651;
trong đó đợt thinking 9 lượt là $0.022640, đợt chia tiền là $0.004825.
Thinking tokens được tính trong output usage.

Code không tự tăng số lượt hoặc retry API khi lỗi. Giữa các request chờ 2 giây.
`summary.json` ghi token từ `usage` và ước tính chi phí theo bảng giá trong `run.json`;
số tiền thực tế kiểm tra trên billing của nhà cung cấp. Lỗi mạng có thể không có usage để đối soát.

## File và cách kiểm lại

| File trong mỗi thư mục run | Nội dung |
|---|---|
| `run.json` | Model/config, seed, giới hạn output, giá tham chiếu, fingerprint source |
| `tasks.jsonl` | Prompt và input; không có đáp án chuẩn |
| `raw.jsonl` | Response API gốc hoặc mã lỗi, append sau từng request |
| `accepted.jsonl` | Mẫu PASS, giữ nguyên output text model |
| `rejected.jsonl` | Mẫu FAIL kèm lý do |
| `errors.jsonl` | Lượt lỗi API hiện còn chưa có response; tách khỏi mẫu model sai |
| `summary.json` | Tổng mẫu, PASS/FAIL, lỗi API, pass rate, usage và chi phí ước tính |

```powershell
python evaluate.py --run data/pilot
python evaluate.py --run data/pilot_easy_json
python evaluate.py --run data/pilot_thinking
python evaluate.py --run data/calibration_small
python build_dataset.py --runs data/pilot data/pilot_easy_json data/pilot_thinking data/calibration_small
python -m unittest discover -s tests -v
```

Chấm lại không gọi API. `completed_responses = accepted + rejected`;
`planned_samples = completed_responses + api_errors_current + not_attempted`.
Pass rate chỉ tính trên response model. Mẫu bị cắt do hết output token không được giữ.
`build_dataset.py` giữ một PASS cho mỗi prompt và một FAIL cho mỗi `(prompt, output)`;
usage/chi phí vẫn tính đầy đủ response nguồn trước loại trùng. Mỗi mẫu ghi `source_run` và `generation_config`.
Fingerprint source và task chuẩn hóa LF/CRLF để có thể chấm lại sau Git checkout trên Windows.

Nếu bị gián đoạn hoặc lỗi API: xử lý credit/quota/key rồi chạy lại lệnh với cùng `--out` và `--resume`.
Response đã có sẽ không gọi lại, kể cả khi model trả sai; lịch sử lỗi được giữ nguyên trong raw log.
Các mã thường gặp: `http_401` (key), `http_402` (billing), `http_403` (quyền),
`http_404` (model/quyền truy cập), `http_429` (quota/rate limit), `network_error` (kết nối).

Sau pilot, nếu model toàn PASS hoặc toàn FAIL, đánh giá độ khó trước khi chạy thêm.
Đợt mới dùng thư mục mới để giữ số liệu pilot, ví dụ:

```powershell
python generate.py --out data/run2 --count 3 --attempts 3 --start-seed 10 --level easy --price-divisor 1000 --json-output
```

Lệnh sinh mới sẽ gọi API và tốn token; output model có thể khác giữa các lần chạy.
Resume dùng config đã lưu, không truyền lại các flag task/JSON/thinking.
`--price-divisor 1000` chia nguyên đơn giá, ship và ngưỡng cho 1000; đơn giá tối thiểu 1 VND,
phần trăm và số lượng giữ nguyên. Task ID mới có hậu tố hệ số, prompt chứa đúng input đã biến đổi.
Đợt `calibration_small` có 2/9 PASS và 1 task vừa PASS vừa FAIL; cỡ mẫu còn nhỏ.
Các run hiện có đều hoàn tất. Log cũ và verifier được giữ để báo cáo cả các đợt không tạo được mẫu PASS.
