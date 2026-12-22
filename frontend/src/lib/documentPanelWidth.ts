/** 가용 폭이 좁으면 두 영역의 최소 폭 비율을 유지한다. */
export function panelBounds(available: number) {
  const min = Math.min(320, available * 320 / 680);
  return { min, max: Math.max(min, available - 360) };
}

export function savedPanelRatio(value: string | null) {
  const ratio = Number(value);
  return ratio > 0 && ratio < 1 ? ratio : null;
}
