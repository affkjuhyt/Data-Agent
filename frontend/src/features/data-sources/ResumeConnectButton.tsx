import { useAppState } from '../../AppStateContext';
import { Button } from '../../design-system/Button';
import type { SourceRow } from '../../lib/v1/sources';
import { resumeDraft } from './connectDraft';
import { doorOf } from './sourceDoors';

/** A database source left without tables goes back into "Thêm nguồn", at its test. */
export function ResumeConnectButton({ source }: { source: SourceRow }) {
  const { navigate } = useAppState();
  const connectionId = source.connection_id;
  if (source.status === 'archived' || !connectionId || doorOf(source.connector) !== 'warehouse')
    return null;
  return (
    <Button
      kind="secondary"
      onClick={() => {
        resumeDraft({ ...source, connection_id: connectionId });
        navigate('data', 'CONNECT', connectionId);
      }}
    >
      Tiếp tục kết nối
    </Button>
  );
}
