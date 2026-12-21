import { fireEvent, screen } from '@testing-library/react';

/** Opens a manage page's filter button (FacetFilter) and returns its list of values. */
export function openFacet(label: string): HTMLElement {
  fireEvent.click(screen.getByRole('button', { name: new RegExp(`^Lọc theo ${label}`) }));
  return screen.getByRole('group', { name: label });
}

/** Closes the open filter panel, which hides the rest of the page from queries while open. */
export function closeFacet(): void {
  fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
}
