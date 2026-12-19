"""Database comments name the review inbox "Hộp duyệt", no longer the removed "Cần bạn" page.

Comments only: no table, column or rule changes. A fresh install's baseline already has them.

Revision ID: v3_0089
Revises: v3_0088
"""

from alembic import op

revision = "v3_0089"
down_revision = "v3_0088"
branch_labels = None
depends_on = None

NEW = """
SET LOCAL ROLE da_owner;
COMMENT ON COLUMN context.knowledge_page_version.change_size IS 'minor, major; major đi qua Hộp duyệt trước khi viết (BR-166)';
COMMENT ON TABLE context.knowledge_run IS 'Một lượt biên soạn (ingest) hoặc rà soát (lint) của Agent Tri thức: số nguồn bỏ qua nhờ mã băm, số trang sửa, số trang dời, phát hiện và yêu cầu trong Hộp duyệt (BR-166). Thêm 10/10/2026. Use case: UC-07-10, UC-07-11.';
COMMENT ON COLUMN context.knowledge_run.hitl_count IS 'Số yêu cầu đã mở trong Hộp duyệt';
COMMENT ON TABLE inbox.hitl_request IS 'Yêu cầu người quyết định trong Hộp duyệt; mọi dịch vụ tạo yêu cầu qua đây. Use case: UC-01-05, UC-01-06, UC-02-07, UC-03-05, UC-04-07, UC-06-04, UC-07-03, UC-07-04, UC-07-07, UC-07-08, UC-08-04, UC-08-06, UC-10-02, UC-10-04, UC-11-07, UC-13-05, UC-13-07, UC-13-08.';
COMMENT ON TABLE acquire.schema_drift IS 'Thay đổi cấu trúc nguồn phát hiện ở một lượt thu và cách xử lý: nhẹ thì agent ánh xạ lại thành phiên bản nháp, nặng thì tạm ngưng nguồn, cách ly dữ liệu lượt và tạo yêu cầu trong Hộp duyệt (BR-152). Use case: UC-14-03.';
RESET ROLE;
"""

OLD = """
SET LOCAL ROLE da_owner;
COMMENT ON COLUMN context.knowledge_page_version.change_size IS 'minor, major; major đi qua Cần bạn trước khi viết (BR-166)';
COMMENT ON TABLE context.knowledge_run IS 'Một lượt biên soạn (ingest) hoặc rà soát (lint) của Agent Tri thức: số nguồn bỏ qua nhờ mã băm, số trang sửa, số trang dời, phát hiện và mục Cần bạn (BR-166). Thêm 10/10/2026. Use case: UC-07-10, UC-07-11.';
COMMENT ON COLUMN context.knowledge_run.hitl_count IS 'Mục Cần bạn đã tạo';
COMMENT ON TABLE inbox.hitl_request IS 'Yêu cầu người quyết định trong Cần bạn; mọi dịch vụ tạo yêu cầu qua đây. Use case: UC-01-05, UC-01-06, UC-02-07, UC-03-05, UC-04-07, UC-06-04, UC-07-03, UC-07-04, UC-07-07, UC-07-08, UC-08-04, UC-08-06, UC-10-02, UC-10-04, UC-11-07, UC-13-05, UC-13-07, UC-13-08.';
COMMENT ON TABLE acquire.schema_drift IS 'Thay đổi cấu trúc nguồn phát hiện ở một lượt thu và cách xử lý: nhẹ thì agent ánh xạ lại thành phiên bản nháp, nặng thì tạm ngưng nguồn, cách ly dữ liệu lượt và tạo yêu cầu Cần bạn (BR-152). Use case: UC-14-03.';
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(NEW)


def downgrade() -> None:
    op.execute(OLD)
