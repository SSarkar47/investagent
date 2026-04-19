export function SkeletonLine({ width = "100%", height = 13 }: { width?: string; height?: number }) {
  return (
    <div
      className="skeleton skeleton-line"
      style={{ width, height, borderRadius: 4 }}
    />
  );
}

export function SkeletonCard() {
  return (
    <div className="skeleton-card">
      <SkeletonLine width="85%" height={13} />
      <div style={{ marginTop: 4 }}>
        <SkeletonLine width="60%" height={11} />
      </div>
      <div style={{ marginTop: 6 }}>
        <SkeletonLine width="40%" height={10} />
      </div>
    </div>
  );
}
