# Team

LAB 19 · Dataset từ environment của bạn. Nhóm 1–3 người · 105 phút trong buổi · nộp 12:45–13:00.

Hai phần: **environment** (task + verifier) và **dataset** (sinh → chấm → lọc). Nộp ba thứ: code, dataset, README một trang. Cách chấm: [RUBRIC.md](RUBRIC.md).

## Thông tin nhóm

- Tên nhóm (`TenNhom`, không dấu, không khoảng trắng): NgoVanTuan
- Lớp: L3A
- Nơi nộp (repo, notebook hoặc thư mục; hình thức tự do, miễn người khác mở ra và hiểu được): https://github.com/ngotuna23a/K5-L34-Track3-Day19-NgoVanTuan-SyntheticDatasetLab (lấy từ remote origin).
- Task nhóm chọn: Tính tiền đơn hàng giả; model trả JSON, verifier kiểm đáp số và format.

## Thành viên

Họ tên đầy đủ và MSSV của mọi thành viên. Nhóm một người chỉ điền dòng 1; nhóm hai người để trống dòng 3.

Vai do nhóm tự chia theo hai phần của lab:

- **Environment:** task, `reset` / action / `step`, chỗ model làm việc.
- **Verifier:** code trả PASS hoặc FAIL kèm lý do, và một ca đã thử lừa verifier (kết quả, và cách vá nếu lách được).
- **Dataset và README:** số lượt sinh, số giữ, vài mẫu bị loại kèm lý do, giới hạn còn thiếu.

| STT | Họ và tên | MSSV | Vai |
| --: | --------- | ---- | --- |
|   1 | Ngô Văn Tuân          | 2A202603630     | Environment, verifier, dataset và README (toàn bộ bài cá nhân) |
|   2 |           |      |     |
|   3 |           |      |     |

## Cá nhân

Mỗi thành viên tự viết một mục bên dưới (chép mẫu, đổi tiêu đề thành họ tên không dấu và MSSV, ví dụ `## NguyenVanAn-20241234`).

## NgoVanTuan-2A202603630

### Phần việc phụ trách

Phụ trách toàn bộ bài cá nhân. Phần 1 đã triển khai trong `environment.py`,
`verifier.py`, `tests/test_verifier.py` và mô tả trong `README.md`.
Phần 2 đã có `generate.py`, `evaluate.py`, `tests/test_pipeline.py` và hướng dẫn `RUN.md`.
Đã chạy 4 đợt qua Anthropic API; `build_dataset.py` tổng hợp và loại trùng dataset,
giữ provenance, response gốc và mẫu bị loại.

### Đóng góp cụ thể

Task yêu cầu tính tổng đơn hàng theo số lượng, đơn giá, giảm giá và phí ship.
Verifier kiểm JSON có đúng một field `answer` là integer không âm và khớp đáp án chuẩn.
Đã thử field trùng theo cả hai thứ tự, nhiều đáp án, văn bản chứa số đúng,
boolean, float, NaN và output quá dài; đều bị loại. Các mẫu đã thử chưa lách được verifier.

Có dùng AI coding assistant (Codex) hỗ trợ lập kế hoạch, triển khai và kiểm thử code hai phần.
Chọn Claude Haiku 4.5 (`claude-haiku-4-5-20251001`). Chạy hard tắt thinking: 0/30 PASS;
easy với JSON schema: 0/30 PASS; hard với JSON schema và thinking: 9/9 PASS.
Đợt easy với tiền chia 1000 và JSON schema đạt 2/9 PASS; seed 2 có cả PASS và FAIL trong cùng cấu hình.
Tổng 78 response: 11 PASS, 67 FAIL (25 sai JSON do Markdown, 42 sai đáp số).
Dataset tổng hợp sau loại trùng gồm 4 prompt PASS và 63 output FAIL khác nhau, ghi nguồn và config.
Usage 37281 input + 4274 output tokens, chi phí ước tính theo usage $0.058651.
Một lỗi mạng đã được retry thành công; lịch sử lỗi vẫn được lưu.

### Bằng chứng

- `python -m unittest discover -s tests -v`: 53 tests PASS trên Python 3.13.9,
  gồm toán, thử lừa, 30 task tham chiếu, API fixture, `.env`, JSON/thinking, chia tiền, LF/CRLF và loại trùng.
- `python environment.py --seed 19 --level hard`: tái tạo task để xem prompt.
- `data/pilot/`, `data/pilot_easy_json/`, `data/pilot_thinking/`, `data/calibration_small/`:
  task, config, raw response, mẫu PASS/FAIL và summary của 4 đợt thực tế.
- `python evaluate.py --run data/pilot`, lặp lại với hai thư mục còn lại:
  chấm lại và tính lại số giữ/loại, usage, chi phí offline, không cần API key.
- `python build_dataset.py --runs data/pilot data/pilot_easy_json data/pilot_thinking data/calibration_small`:
  chấm lại toàn bộ và tạo `data/final/` offline; 78 response → 4 prompt PASS, 63 output FAIL khác nhau.
- Đáp án tham chiếu của 10 task hard đã khớp khi kiểm độc lập bằng `Decimal`.
