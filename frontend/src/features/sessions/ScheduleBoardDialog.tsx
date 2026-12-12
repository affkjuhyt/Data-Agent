import { useState } from 'react';
import { Button } from '../../design-system/Button';
import { Dialog } from '../../design-system/Dialog';
import { Select } from '../../design-system/Select';
import { CADENCE, type Cadence, scheduleSession } from '../../lib/v1/reports';
import { useV1Mutation } from '../../lib/v1/useV1';

/*
 * "Lên lịch gửi" (AN-11): a board refreshed and sent on a schedule is its session's scheduled
 * report. The schedule is made here with a cadence; recipients, sections and a test are its setup
 * page's, opened next.
 */
export function ScheduleBoardDialog({
  workspaceId,
  title,
  onClose,
  onScheduled,
}: {
  workspaceId: string;
  title: string;
  onClose: () => void;
  onScheduled: (reportId: string) => void;
}) {
  const [cadence, setCadence] = useState<Cadence>('weekly');
  const schedule = useV1Mutation(() => scheduleSession(workspaceId, title, cadence), {
    onSuccess: (made) => onScheduled(made.id),
  });
  return (
    <Dialog
      open
      title="Lên lịch gửi bảng"
      onClose={onClose}
      footer={
        <>
          <Button kind="ghost" onClick={onClose}>
            Huỷ
          </Button>
          <Button kind="primary" loading={schedule.pending} onClick={() => schedule.run()}>
            Lên lịch
          </Button>
        </>
      }
    >
      <Select
        label="Nhịp gửi"
        value={cadence}
        onChange={(v) => setCadence(v as Cadence)}
        options={(Object.keys(CADENCE) as Cadence[]).map((c) => ({
          value: c,
          label: CADENCE[c].label,
        }))}
      />
      <p className="text-muted-foreground da-caption">
        Mỗi lần gửi, các ô có truy vấn được chạy lại rồi dựng thành báo cáo. Sau khi lên lịch, thêm
        người nhận và gửi thử ở trang báo cáo.
      </p>
      {schedule.error && (
        <p className="text-error da-caption">Không lên lịch được: {schedule.error.message}</p>
      )}
    </Dialog>
  );
}
