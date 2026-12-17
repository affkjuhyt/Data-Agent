import { useAppState } from '../../AppStateContext';
import { Button } from '../../design-system/Button';
import type { SourceRow } from '../../lib/v1/sources';
import { resumeDraft } from './connectDraft';
import { doorOf } from './sourceDoors';

/** A database source left without tables goes back into the connect flow, at its test. */
export function ResumeConnectButton({ source }: { source: SourceRow }) {
  const { navigate } = useAppState();
  if (source.status === 'archived' || doorOf(source.connector) !== 'warehouse') return null;
  return (
    <Button
      kind="secondary"
      onClick={() => {
        resumeDraft(source);
        navigate('data', 'CONNECT', source.connector);
      }}
    >
      Tiếp tục kết nối
    </Button>
  );
}
