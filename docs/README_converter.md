# Hướng dẫn sử dụng công cụ chuyển đổi dữ liệu

**RapidFlow-APX | CV02 – IF-2**

Script `scripts/convert_graph_format.py` chuyển đổi dữ liệu giữa định dạng JSON của nhóm và định dạng văn bản của RapidFlow. Thành viên có thể tự chạy và kiểm tra kết quả bằng các bước dưới đây.

## 1. Chuẩn bị

- Lấy phiên bản repository có chứa `scripts/convert_graph_format.py`.
- Cài Python 3.11 (đã kiểm tra với Python 3.11.7). Script chỉ dùng thư viện chuẩn, không cần `pip install`.
- Mở terminal PowerShell tại thư mục gốc `Seminar_RapidFlow` (thư mục có `scripts/` và `tests/`).

```powershell
python --version
python -B scripts/convert_graph_format.py --help
```

Hai chức năng chính:

| Lệnh | Công dụng |
|---|---|
| `json-to-graph` | Chuyển một workload JSON/JSONL sang RapidFlow text. |
| `graph-to-json` | Khôi phục JSON nguồn từ bundle đã chuyển đổi hoặc chuyển RapidFlow text thuần sang APX JSON. |

## 2. Chạy thử: JSON → RapidFlow

Dùng file có sẵn `witness_01_diamond_k1.json` trong bộ kiểm DSTAR-03. Ví dụ này có truy vấn Diamond (4 đỉnh, 5 cạnh), đồ thị dữ liệu 6 đỉnh, 3 cạnh ban đầu, k = 1 và 4 cập nhật.

Chạy lần lượt các lệnh sau trong **cùng một phiên PowerShell**:

```powershell
$src = 'tests/fixtures/dstar03/workloads/witness_01_diamond_k1.json'
$out = '../converter_check_' + (Get-Date -Format 'yyyyMMdd_HHmmss_fff')
python -B scripts/convert_graph_format.py json-to-graph --input $src --output-dir $out
```

`--input` là file nguồn; `--output-dir` là thư mục cha chứa kết quả. Script tự tạo thư mục con cho workload. Đầu ra đặt ngoài repo và có tên theo thời điểm chạy để tránh ghi đè.

Nếu thành công, terminal in thông tin JSON, trong đó có `output_directory` (đường dẫn kết quả), `validation` (kiểm tra dữ liệu) và `sha256` (mã băm các file). Không nhầm thông tin JSON in trên terminal với một file báo cáo được tạo thêm.

## 3. Xem và đối chiếu dữ liệu đầu ra

Với ví dụ trên, thư mục kết quả dự kiến là:

```text
converter_check_<thoi_diem>/
└── dstar03_witness_01_diamond_k1_2f6ba95e66/
    ├── data.graph
    ├── query.graph
    ├── stream.update
    └── metadata.json
```

Dùng lệnh sau sau khi bước 2 thành công:

```powershell
$bundle = Join-Path $out 'dstar03_witness_01_diamond_k1_2f6ba95e66'
Get-Content "$bundle/data.graph"
Get-Content "$bundle/query.graph"
Get-Content "$bundle/stream.update"
```

Nếu chuyển workload khác, dùng đúng đường dẫn `output_directory` mà script in ra thay cho `$bundle`.

| File | Nội dung | Kỳ vọng trong ví dụ |
|---|---|---|
| `data.graph` | Đồ thị dữ liệu ban đầu G | 6 đỉnh, 3 cạnh |
| `query.graph` | Đồ thị truy vấn Q | 4 đỉnh, 5 cạnh |
| `stream.update` | Chuỗi thêm/xóa cạnh | 4 cập nhật |
| `metadata.json` | Ánh xạ ID, nhãn, k, thông tin bổ sung và mã băm | Phục vụ khôi phục JSON nguồn |

Cú pháp: `v id label` là một đỉnh; `e u v label` trong file graph là một cạnh. Trong stream, `e` là thêm cạnh và `-e` là xóa cạnh.

**Kết quả kỳ vọng:**

| `data.graph` | `query.graph` |
|---|---|
| `v 0 0` | `v 0 0` |
| `v 1 1` | `v 1 1` |
| `v 2 2` | `v 2 2` |
| `v 3 3` | `v 3 3` |
| `v 4 4` | `e 0 1 0` |
| `v 5 5` | `e 0 2 0` |
| `e 1 2 0` | `e 1 2 0` |
| `e 1 3 0` | `e 1 3 0` |
| `e 2 3 0` | `e 2 3 0` |

`stream.update`:

```text
e 0 1 0
e 4 5 0
-e 4 5 0
-e 0 1 0
```

Nhãn đỉnh gốc 10, 20, 30, 40, 50, 60 được mã hóa thành 0, 1, 2, 3, 4, 5. Q và G dùng chung bảng ánh xạ nhãn; điều kiện so khớp nhãn được bảo toàn. ID đỉnh cũng được chuẩn hóa nếu cần. `metadata.json` lưu cách giải mã để khôi phục giá trị và kiểu dữ liệu ban đầu. Không xóa metadata nếu cần khôi phục JSON nguồn.

## 4. Chạy chiều ngược: RapidFlow → JSON

```powershell
$restored = Join-Path $out 'restored.json'
python -B scripts/convert_graph_format.py graph-to-json --input-dir $bundle --output $restored
```

Khi khôi phục thành công, terminal của ví dụ trên có các trường:

| Trường | Kết quả kỳ vọng |
|---|---|
| `mode` | `source_restoration` |
| `graph_file_hashes_verified` | `true` |
| `selected_object_logical_sha256_verified` | `true` |
| `source_hash_verification_status` | `LOGICAL_HASH_MATCH` |

File JSON khôi phục nằm tại `$restored`. Cấu trúc đồ thị được đọc từ ba file text, không lấy từ bản sao đồ thị trong metadata.

## 5. Tự kiểm tra kết quả (không phụ thuộc vào thông báo của converter)

So sánh nội dung JSON gốc với JSON vừa khôi phục:

```powershell
python -B -c "import json,sys; a=json.load(open(sys.argv[1],encoding='utf-8')); b=json.load(open(sys.argv[2],encoding='utf-8')); assert json.dumps(a,sort_keys=True)==json.dumps(b,sort_keys=True), 'FAIL: JSON differs'; print('PASS: JSON goc va JSON khoi phuc trung khop')" $src $restored
```

Kết quả mong đợi:

```text
PASS: JSON goc va JSON khoi phuc trung khop
```

Phép kiểm này gọi thư viện JSON chuẩn, không gọi converter, bỏ qua khác biệt về khoảng trắng và thứ tự khóa đối tượng, nhưng vẫn đối chiếu nội dung, kiểu giá trị và thứ tự phần tử trong mảng. Kết hợp với việc đối chiếu trực tiếp ba file ở bước 3, đây là một bài kiểm thử chuyển đổi hai chiều (round-trip).

Có thể kiểm tra thêm mã băm file đầu ra bằng `Get-FileHash -Algorithm SHA256 "$bundle/data.graph"` rồi đối chiếu với trường `sha256` mà converter in ra. Mã băm xác minh tính nhất quán, không phải chữ ký xác thực nguồn.

## 6. Sử dụng với dữ liệu khác

Script hỗ trợ DSTAR-02 (JSONL), DSTAR-03 (JSON workload) và APX (JSON workload hoặc manifest được hỗ trợ). Mỗi lần gọi chỉ xử lý **một ca**, không tự chuyển toàn bộ manifest/corpus.

**Chọn ca đầu tiên của file JSONL:**

```powershell
python -B scripts/convert_graph_format.py json-to-graph --input tests/fixtures/dstar02/corpus_840/seed1_cases.jsonl --case-index 0 --output-dir ../converter_corpus_check
```

`--case-index` đếm từ 0. Có thể chọn theo `--case-id` đối với mã ca DSTAR-02 hoặc APX manifest; không dùng cả hai tham số cùng lúc. Chuyển đổi ngược chỉ khôi phục ca được chọn, không tái tạo toàn bộ JSONL/manifest.

**Chuyển RapidFlow text thuần sang APX JSON:** nếu đã có thư mục `../rapidflow_input` chứa đúng `data.graph`, `query.graph`, `stream.update` nhưng không có `metadata.json`, chạy:

```powershell
python -B scripts/convert_graph_format.py graph-to-json --input-dir ../rapidflow_input --output ../apx_converted.json --k 1
```

Thay đường dẫn và k theo workload thật. Phải thỏa 0 ≤ k < λ(Q). Trường hợp này tạo JSON APX từ ID và nhãn số hiện có; không thể khôi phục các nhãn gốc hoặc thông tin đã mất. Đây là `format_conversion`, không phải `source_restoration`.

## 7. Lưu ý và xử lý lỗi

| Tình huống | Cách xử lý |
|---|---|
| Không tìm thấy script hoặc file nguồn | Kiểm tra terminal đang ở thư mục gốc repository và đường dẫn có tồn tại. |
| `Output already exists` hoặc lỗi thư mục kết quả đã tồn tại | Chọn đầu ra mới; script không ghi đè. |
| `SHA-256 mismatch` | Kiểm tra lại bundle gốc; không sửa file hoặc mã băm để ép PASS. |
| Thiếu `metadata.json` | Dùng lại metadata gốc để phục hồi đầy đủ, hoặc dùng `--k` nếu chỉ cần tạo JSON APX từ text thuần. |
| Cập nhật hoặc k không hợp lệ | Kiểm tra Q, G, nhãn và chuỗi cập nhật; không bỏ qua lỗi. |

Không dùng `--allow-unverified-source` khi nghiệm thu; tham số này chỉ cho phép thiếu hash logic nguồn trong trường hợp được đánh dấu chưa xác minh, không bỏ qua hash sai.

Kết quả thử trên Diamond k=1 đã được người phát triển tự chạy thành công bằng Python 3.11.7. Kiểm thử round-trip chứng minh bảo toàn nội dung của ca được kiểm tra, không thay thế kiểm thử ngữ nghĩa matching bằng M0 trên nhiều ca hoặc kiểm thử chạy binary native. `native_profile_compatible: true` chỉ là tương thích định dạng tĩnh; `native_runtime_tested: false` nghĩa là chưa thực thi binary. RapidFlow gốc là baseline khớp chính xác, không tự hỗ trợ khớp xấp xỉ chỉ vì metadata có k.

Sau khi thử, chạy `git status --short` để kiểm tra không phát sinh file thử nghiệm trong repo. Giữ script và hướng dẫn; không commit thư mục `converter_check_*`, JSON khôi phục hay ZIP bằng chứng vào repository. Có thể dọn thư mục thử nghiệm bên ngoài repo khi không còn cần.
