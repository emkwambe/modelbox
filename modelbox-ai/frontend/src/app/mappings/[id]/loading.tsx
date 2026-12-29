/** Shown while /mappings/<id>'s code is being fetched on navigation. */

import { LoadingState } from '@/components/ui';

export default function MappingLoading() {
  return <LoadingState label="Loading the mapping…" />;
}
