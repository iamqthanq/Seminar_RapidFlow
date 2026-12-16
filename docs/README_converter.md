# Công cụ Chuyển Đổi Định Dạng Đồ Thị RapidFlow (`scripts/convert_graph_format.py`)

Công cụ này chuyển đổi hai chiều giữa các định dạng JSON của dự án (`DSTAR-02`, `DSTAR-03`, `APX JSON`, `APX manifest`) và định dạng văn bản RapidFlow (`data.graph`, `query.graph`, `stream.update`), đồng thời hỗ trợ **Dataset Mode** (`codec.json` dùng chung cho nhiều truy vấn `Q` và ngưỡng `k`) và **đăng ký trực tiếp** dữ liệu `.graph`/`.update`.

---

## 1. Kiến trúc và Lệnh chính

Gồm 3 lệnh con:
1. `json-to-graph`: Chuyển 1 workload JSON/JSONL sang văn bản RapidFlow.
   - Mặc định (`--mode lossless`): tạo thư mục độc lập với `rf40-meta-v2` (`metadata.json` nén gọn).
   - `--mode dataset`: dùng chung `data.graph`, `streams/<stream_id>.update`, `layouts/<d12>_<s12>_<l16>_layout.json`, và `codec.json` ổn định qua nhiều `(Q, k)`, lưu mỗi query tại `queries/<query_id>/query.graph` và từng lần chạy tại `runs/<run_id>/manifest.json`.
   - Khi dùng `--codec` với codec thuộc `raw_identity_sparse` (từ `register-dataset` trên đồ thị rải rác), `json-to-graph --mode lossless` và `--mode dataset` sẽ từ chối tái sử dụng codec không khớp không gian ID đặc `0..N-1`.
2. `graph-to-json`: Phục hồi JSON gốc từ bundle lossless (`rf40-meta-v2` hoặc legacy `if2-step2.2-v1`), từ run directory dataset mode (`manifest.json`), hoặc chuyển trực tiếp `.graph`/`.update` thuần sang APX JSON với `--k`.
3. `register-dataset`: Kiểm tra tính hợp lệ và tạo `codec.json` + `manifest.json` trực tiếp trên cặp file `.graph` / `.update` gốc (không cần qua JSON).

Xem trợ giúp đầy đủ:
```bash
python3 -B scripts/convert_graph_format.py --help
python3 -B scripts/convert_graph_format.py json-to-graph --help
```

---

## 2. Chuyển Đổi Lossless (`--mode lossless`, mặc định)

### Linux / bash
```bash
src="tests/fixtures/dstar03/workloads/witness_01_diamond_k1.json"
out="../converter_out_lossless"

python3 -B scripts/convert_graph_format.py json-to-graph \
  --input "$src" \
  --output-dir "$out"
```

### Windows PowerShell
```powershell
$src = "tests/fixtures/dstar03/workloads/witness_01_diamond_k1.json"
$out = "../converter_out_lossless"

python -B scripts/convert_graph_format.py json-to-graph `
  --input $src `
  --output-dir $out
```

Với JSONL hoặc APX manifest nhiều workload, chỉ định đúng 1 case bằng `--case-id` hoặc `--case-index`:
```bash
python3 -B scripts/convert_graph_format.py json-to-graph \
  --input tests/fixtures/dstar02/corpus_840/seed1_cases.jsonl \
  --case-index 0 \
  --output-dir ../converter_corpus_check
```

---

## 3. Chế Độ Dataset Dùng Chung Cho Nhiều `(Q, k)` (`--mode dataset`)

Dùng `--mode dataset` khi cùng 1 đồ thị dữ liệu `G` và luồng `S` được thử nghiệm với nhiều truy vấn `Q` và nhiều `k`. `data.graph`, `codec.json` và `streams/<stream_id>.update` chỉ ghi 1 lần và kiểm tra SHA-256 ở các lần chạy sau:

```bash
ds="../rapidflow_dataset_exp1"

# Chạy 1: khởi tạo data.graph, streams/s1.update, codec.json và Diamond k=0
python3 -B scripts/convert_graph_format.py json-to-graph \
  --input path/to/diamond_k0.json \
  --output-dir "$ds" \
  --mode dataset \
  --dataset-id exp1 \
  --stream-id s1 \
  --query-id diamond

# Chạy 2: tự động tái sử dụng data.graph, streams/s1.update và codec.json (chỉ tạo K4 query + manifest)
python3 -B scripts/convert_graph_format.py json-to-graph \
  --input path/to/k4_k2.json \
  --output-dir "$ds" \
  --mode dataset \
  --dataset-id exp1 \
  --stream-id s1 \
  --query-id k4
```

Nếu `Q` có nhãn mới chưa xuất hiện trong `G/S`:
- Mặc định: nhãn mới của `Q` được gán mã **cục bộ trong run manifest** (`query_label_extensions`); `codec.json`, `data.graph`, `stream.update` giữ nguyên SHA-256.
- Nếu muốn mở rộng codec chính thức: thêm cờ `--extend-codec` để tạo snapshot `codec_v2.json` nối đuôi, không ghi đè `codec.json`. Khi kết hợp `--preserve-numeric-codes --extend-codec` trên nhãn chuỗi mới, `codec_v2.json` ghi nhận `numeric_preserved=false, numeric_prefix_preserved=true` để giữ nguyên mã số gốc ở các nhãn cũ mà không gây lỗi đọc khi nối thêm nhãn chuỗi.

---

## 4. Đăng Ký Trực Tiếp Dataset `.graph` / `.update` (`register-dataset`)

Phù hợp cho file RapidFlow text có sẵn (như `data/pilots/`):
```bash
python3 -B scripts/convert_graph_format.py register-dataset \
  --data-graph data/pilots/pilot_a_exact_data.graph \
  --stream data/pilots/pilot_a_exact_stream.graph \
  --query-graph data/pilots/pilot_a_exact_query.graph \
  --k 0 \
  --output-dir ../pilot_a_registered \
  --dataset-id pilot_a
```
Mặc định bật đăng ký đồng nhất mã số (`numeric_preserved=true`); không cho phép `--no-preserve-numeric-codes` trên `register-dataset` vì tệp văn bản gốc được tham chiếu trực tiếp không qua biên dịch lại. Thêm `--native-strict` để từ chối ID rải rác, nhãn âm, sentinel `UINT32_MAX-1`/`UINT32_MAX` hoặc vượt `uint32` ở cả `G`, `Q`, `S`.

---

## 5. Chuyển Ngược (`graph-to-json`) & Tương Thích Ngược Legacy `v1`

- Khôi phục từ bundle `rf40-meta-v2` hoặc **legacy `if2-step2.2-v1`** hoặc run directory `dataset mode`:
```bash
python3 -B scripts/convert_graph_format.py graph-to-json \
  --input-dir "$bundle_or_run_dir" \
  --output ../restored.json
```
- Nếu bundle legacy `if2-step2.2-v1` thiếu trường `selected_object_logical_sha256`, cần truyền rõ `--allow-unverified-source` (báo cáo sẽ gắn nhãn `UNVERIFIED_SOURCE_HASH_MISSING`; không bao giờ bỏ qua SHA-256 sai lệch).
- Nếu thư mục bundle do converter quản lý bị thiếu `metadata.json`/`manifest.json` (còn `.rf40-managed`/`codec.json`/`runs/`), `graph-to-json` sẽ từ chối fallback âm thầm trừ khi truyền rõ `--allow-incomplete-managed-fallback`.
- Nếu thư mục chỉ có 3 file văn bản (`data.graph`, `query.graph`, `stream.update`) thuần do người dùng tự tạo: truyền `--k`:
```bash
python3 -B scripts/convert_graph_format.py graph-to-json \
  --input-dir ../rapidflow_input \
  --output ../apx_converted.json \
  --k 1
```

---

## 6. Kiểm Chứng Độc Lập (`verify_converter_independent.py`)

Kiểm tra chéo ngữ nghĩa `G0..Gt`, thứ tự đỉnh/cạnh chuẩn của `Q`, và đối chiếu M0 tuple parity (`--m0-parity` trên đồ thị nhỏ) mà không import mã nguồn converter:
```bash
python3 -B scripts/verify_converter_independent.py \
  --source tests/fixtures/dstar03/workloads/witness_01_diamond_k1.json \
  --bundle-dir "$bundle_or_run_dir" \
  --m0-parity
```

---

## 7. Ràng Buộc & Giới Hạn Tài Nguyên

- Bộ lọc nhập mặc định giới hạn kích thước đầu vào (`--max-input-bytes`), số đỉnh (`--max-vertices`), số cạnh (`--max-edges`), số cập nhật (`--max-updates`), số đỉnh query (`--max-query-vertices` mặc định `256` trước bước tính `lambda(Q)`), kích thước metadata/codec/layout/manifest (`--max-metadata-bytes`), và dung lượng trống ổ đĩa trước khi ghi.
- `--native-strict`: từ chối giá trị vượt giới hạn `int64` của APX (`json_mini.h`) và từ chối cấu hình không tương thích profile native.
- Không tự ý ghi đè thư mục/file đầu ra đã tồn tại; ghi qua thư mục staging riêng từng tiến trình với lock `O_CREAT | O_EXCL` và công bố `metadata.json`/`manifest.json` sau cùng.
- Công cụ chỉ kiểm tra và chuyển đổi dữ liệu; **không** chạy thực thi binary M0/M2 C++ trừ khi chạy công cụ kiểm chứng riêng.
