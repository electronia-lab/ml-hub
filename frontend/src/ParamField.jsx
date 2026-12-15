export default function ParamField({ name, spec, value, onChange }) {
  const id = `p-${name}`;
  if (spec.type === "choice") {
    return (
      <label htmlFor={id}>
        <span>{name}</span>
        <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
          {spec.options.map((o) => <option key={o}>{o}</option>)}
        </select>
      </label>
    );
  }
  if (spec.type === "bool") {
    return (
      <label htmlFor={id} className="check">
        <input id={id} type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} />
        <span>{name}</span>
      </label>
    );
  }
  return (
    <label htmlFor={id}>
      <span>{name}{spec.nullable ? " (vide = illimité)" : ""}</span>
      <input
        id={id}
        type="number"
        value={value ?? ""}
        min={spec.min}
        max={spec.max}
        step={spec.type === "int" ? 1 : spec.step || "any"}
        onChange={(e) => onChange(e.target.value)}
      />
    </label>
  );
}
