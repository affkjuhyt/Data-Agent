import { PageHeader } from '../../components/shell/PageHeader';

/*
 * The one Hệ thống door. Mô hình AI, Tích hợp and Giám sát stay their own pages; the strip
 * above this header (DoorLinks) opens them.
 */
export default function SystemPage() {
  return (
    <div className="flex flex-col gap-[20px] px-da-3xl py-da-xl max-[767px]:px-da-lg">
      <PageHeader
        title="Hệ thống"
        description="Mô hình AI đang phục vụ, các tích hợp và tình trạng vận hành."
      />
    </div>
  );
}
