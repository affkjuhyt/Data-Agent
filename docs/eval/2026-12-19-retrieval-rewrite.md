# Câu tìm tài liệu: nguyên câu, regex, model (19/12/2026)

- **Mã:** ảnh worker-agent đang chạy trên cụm (deploy `8e8511c0`, digest `c804450c…`), đè bằng `backend/` của nhánh
  `feat/doc-query-by-model` qua `PYTHONPATH`, trong một pod đo tạm `app=worker-agent-eval`. Bản regex là
  `documents/query_rewrite.py` của `main` trước commit này.
- **Model:** vai `planner` của LiteLLM = Qwen3.6-35B-A3B-AWQ (vLLM `:8001`).
- **Dữ liệu:** DS-AW, `model/eval/cases/retrieval.jsonl`, 162 case. 10 case gắn `follow-up` có `history` (4 case cũ
  thêm lịch sử, 6 case mới dùng lại gold của case sẵn có).
- **Lệnh:** vòng `retrieve` của `documents/retrieval_eval.py`, một lượt mỗi cách viết câu; nay là
  `make eval-retrieval RETRIEVAL_ARGS=--rewrite model` (`none` là mặc định).
- **Các nửa:** từ khoá, dense và rerank chạy. Endpoint sparse (`:8003/embed_sparse`) trả 424 ở mọi lượt gọi của cả
  ba lần đo, nên số dưới đây là không có nửa sparse.

| Cách viết câu | Đạt | recall@1 | recall@3 | MRR | not-found | Nối tiếp |
| --- | --- | --- | --- | --- | --- | --- |
| nguyên câu | 147/162 | 0,899 | 0,914 | 0,907 | 0,870 | 8/10 |
| regex (`query_rewrite.py`) | 148/162 | 0,892 | 0,921 | 0,907 | 0,870 | 9/10 |
| model, prompt đầu | 152/162 | 0,907 | 0,950 | 0,927 | — | 10/10 |
| model, prompt sửa | 154/162 | 0,921 | 0,964 | 0,941 | 0,870 | 10/10 |

Không case nào đạt với regex hay nguyên câu mà trượt với model (prompt sửa). Thêm sáu case đạt so với regex:
`ret-031`, `ret-032`, `ret-033`, `ret-035` (không dấu), `ret-101`, `ret-161`.

Prompt đầu có hai lỗi:
- Nó luôn viết tiếng Việt, nên dịch câu tiếng Anh: "wat torque for pedal" thành "mô-men xoắn của bàn đạp", và
  `ret-146` trượt.
- Với câu nối tiếp nó chép lại câu của lượt trước: "Còn trên 60 sản phẩm thì sao?" thành câu về mức 25–40 sản phẩm.
  Case vẫn đạt vì gold là cả văn bản đó.

Prompt sửa thêm ba chỉ dẫn:
- viết cùng ngôn ngữ với câu hỏi;
- tiếng Việt không dấu thì viết lại có dấu;
- câu nối tiếp giữ điều nó mới hỏi.

Mười câu nối tiếp sau đó đều được viết đúng ý (ví dụ "Đại lý mua từ 60 sản phẩm được chiết khấu bao nhiêu?").
