import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { useCapabilities } from '../../components/shell/useCapabilities';
import { LinkCard } from '../../design-system/LinkCard';
import { formatNumber } from '../../lib/formatVN';
import { listModels, listUsers } from '../../lib/v1/api';
import { useV1 } from '../../lib/v1/useV1';

/*
 * "v3.1 · Quản trị" (2164:16316, UC-11-01): its entries in a 3-column grid (cards 40px icon slot,
 * Heading 2 title). Each opens the matching admin section. The "Cần bạn để ý" line of the design
 * needs pending access requests and data-subject requests, which have no list endpoint yet.
 */
export default function AdminPage() {
  const { navigate } = useAppState();
  // Separation of duties: the org admin holds `admin` only, so the audit log (audit_read) and
  // data-subject requests (compliance) are offered only to those who may open them, as on the
  // rail; and an auditor, who reaches Quản trị for the log, is not shown (or sent to) admin's lists.
  const held = useCapabilities();
  const isAdmin = held.has('admin');
  const users = useV1(['listUsers'], isAdmin ? listUsers : null);
  const models = useV1(['listModels'], isAdmin ? listModels : null);

  // Only accounts in use: a disabled or departed one stays listed in Người & quyền, not counted.
  const active = users.data?.items.filter((u) => u.status === 'active');
  const people = active?.filter((u) => u.kind === 'person').length;
  const agents = active?.filter((u) => u.kind === 'agent').length;

  const open = (section: string) => () => navigate('admin', section);

  return (
    <div className="flex flex-col gap-[20px] px-da-3xl py-da-xl">
      <PageHeader
        title="Quản trị"
        description="Ai được làm gì, agent tuân theo luật nào, dùng mô hình nào và mọi việc được ghi lại ra sao."
      />
      <div className="grid grid-cols-3 gap-da-xl max-[1279px]:grid-cols-2">
        {isAdmin && (
          <>
            <LinkCard
              icon="lock"
              iconSlot={40}
              titleSize="md"
              title="Người & quyền"
              onOpen={open('USERS')}
            >
              {people !== undefined && (
                <span className="text-muted-foreground da-body-small">
                  {formatNumber(people)} người · {agents} agent
                </span>
              )}
            </LinkCard>
            <LinkCard
              icon="database"
              iconSlot={40}
              titleSize="md"
              title="Tích hợp"
              onOpen={open('INTEGRATIONS')}
            >
              <span className="text-muted-foreground da-body-small">Client API và MCP</span>
            </LinkCard>
          </>
        )}
        {/* compliance reads its routing log there (GET /v1/admin/model-route-decisions); the
            count is admin's list. */}
        {(isAdmin || held.has('compliance')) && (
          <LinkCard
            icon="agent"
            iconSlot={40}
            titleSize="md"
            title="Mô hình AI"
            onOpen={open('MODELS')}
          >
            {models.data && (
              <span className="text-muted-foreground da-body-small">
                {/* a task has a row per route (primary, a testing candidate): count the tasks */}
                {new Set(models.data.items.map((m) => m.task)).size} loại tác vụ
              </span>
            )}
          </LinkCard>
        )}
        {/* Any member: the spaces they belong to, the policies to whoever may ask (GET
            /v1/policies is ask's) and their own access requests, every one for a steward. */}
        <LinkCard
          icon="layers"
          iconSlot={40}
          titleSize="md"
          title="Data Space"
          onOpen={open('DATA_SPACES')}
        >
          <span className="text-muted-foreground da-body-small">Thành viên, nguồn và quyền</span>
        </LinkCard>
        {held.has('ask') && (
          <LinkCard
            icon="sliders"
            iconSlot={40}
            titleSize="md"
            title="Chính sách & quy tắc"
            onOpen={open('POLICIES')}
          >
            <span className="text-muted-foreground da-body-small">
              Chính sách dữ liệu và hành vi của agent
            </span>
          </LinkCard>
        )}
        <LinkCard
          icon="key"
          iconSlot={40}
          titleSize="md"
          title="Yêu cầu quyền"
          onOpen={open('ACCESS_REQUESTS')}
        >
          <span className="text-muted-foreground da-body-small">
            Xin và duyệt quyền có thời hạn
          </span>
        </LinkCard>
        {held.has('audit_read') && (
          <LinkCard
            icon="file"
            iconSlot={40}
            titleSize="md"
            title="Kiểm toán"
            onOpen={open('AUDIT')}
          >
            <span className="text-muted-foreground da-body-small">
              Ai đã làm gì, khi nào, thay ai
            </span>
          </LinkCard>
        )}
        {held.has('compliance') && (
          <LinkCard
            icon="eye"
            iconSlot={40}
            titleSize="md"
            title="Quyền riêng tư"
            onOpen={open('PRIVACY')}
          >
            <span className="text-muted-foreground da-body-small">Yêu cầu của chủ thể dữ liệu</span>
          </LinkCard>
        )}
      </div>
    </div>
  );
}
