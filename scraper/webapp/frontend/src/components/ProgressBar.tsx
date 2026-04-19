type Props = {
  value: number;
  size?: "sm" | "md";
};

function colorClass(value: number): string {
  if (value >= 80) return "green";
  if (value >= 50) return "amber";
  return "red";
}

export function ProgressBar({ value, size = "sm" }: Props) {
  const cls = colorClass(value);
  return (
    <div className={`progress-track${size === "md" ? " md" : ""}`}>
      <div
        className={`progress-fill ${cls}`}
        style={{ width: `${Math.min(100, Math.max(0, value))}%` }}
      />
    </div>
  );
}

export { colorClass };
