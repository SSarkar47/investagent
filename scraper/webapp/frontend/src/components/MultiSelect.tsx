import { ChevronDown, Search, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

type Props = {
  label: string;
  options: string[];
  selected: string[];
  onChange: (values: string[]) => void;
};

export function MultiSelect({ label, options, selected, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const wrapperRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function handleClick(e: MouseEvent) {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target as Node)) {
        setOpen(false);
        setQuery("");
      }
    }
    if (open) document.addEventListener("mousedown", handleClick);
    return () => document.removeEventListener("mousedown", handleClick);
  }, [open]);

  const filtered = options.filter((opt) =>
    opt.toLowerCase().includes(query.toLowerCase())
  );

  const toggle = (value: string) => {
    onChange(
      selected.includes(value)
        ? selected.filter((v) => v !== value)
        : [...selected, value]
    );
  };

  const clearAll = (e: React.MouseEvent) => {
    e.stopPropagation();
    onChange([]);
  };

  return (
    <div className="ms-wrapper" ref={wrapperRef}>
      <button
        type="button"
        className={`ms-trigger${open ? " open" : ""}`}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
          {selected.length === 0
            ? `All ${label}`
            : selected.length === 1
            ? selected[0]
            : `${label}`}
        </span>
        <span style={{ display: "flex", alignItems: "center", gap: 4, flexShrink: 0 }}>
          {selected.length > 0 && (
            <span className="ms-count">{selected.length}</span>
          )}
          <ChevronDown size={14} />
        </span>
      </button>

      {open && (
        <div className="ms-panel">
          {options.length > 6 && (
            <div className="ms-search">
              <Search size={13} style={{ color: "var(--text-muted)" }} />
              <input
                autoFocus
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={`Search ${label.toLowerCase()}…`}
              />
              {query && (
                <button
                  type="button"
                  style={{ background: "none", border: "none", cursor: "pointer", padding: 0, display: "flex" }}
                  onClick={() => setQuery("")}
                >
                  <X size={12} style={{ color: "var(--text-muted)" }} />
                </button>
              )}
            </div>
          )}

          <div className="ms-list">
            {filtered.length === 0 ? (
              <div className="ms-empty">No options match</div>
            ) : (
              filtered.map((opt) => (
                <label
                  key={opt}
                  className={`ms-option${selected.includes(opt) ? " selected" : ""}`}
                >
                  <input
                    type="checkbox"
                    checked={selected.includes(opt)}
                    onChange={() => toggle(opt)}
                  />
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {opt}
                  </span>
                </label>
              ))
            )}
          </div>

          <div className="ms-footer">
            <span>{selected.length} of {options.length} selected</span>
            {selected.length > 0 && (
              <button
                type="button"
                style={{ background: "none", border: "none", cursor: "pointer", fontSize: 11, color: "var(--error)", padding: 0, fontFamily: "inherit" }}
                onClick={clearAll}
              >
                Clear all
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
