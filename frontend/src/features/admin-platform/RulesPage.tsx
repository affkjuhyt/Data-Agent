import { PageHeader } from '../../components/shell/PageHeader';
import { listMyRules } from '../../lib/v1/api';
import { useV1 } from '../../lib/v1/useV1';
import { RulesPanel } from './RulesPanel';

/** "Cài đặt · Quy tắc tự trả lời": the viewer's rules that answer requests for them. */
export default function RulesPage() {
  const rules = useV1(['listMyRules'], listMyRules);
  return (
    <div className="flex flex-col">
      <PageHeader
        bordered
        breadcrumb={['Cài đặt', 'Quy tắc tự trả lời']}
        title="Quy tắc tự trả lời"
        description="Các quy tắc bạn tạo từ quyết định trước đây; agent làm theo chúng thay vì hỏi lại."
      />
      <RulesPanel rules={rules} className="max-w-[560px]" />
    </div>
  );
}
