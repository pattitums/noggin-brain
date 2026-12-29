// Picks the space (Personal, Work...) the dashboard and the brain work in. Hidden with only one space.
export default function SpacePicker({ spaces, space, onChange, className = "" }) {
  if (!spaces || spaces.length < 2) return null;
  return (
    <select className={`space-pick ${className}`} value={space} onChange={(e) => onChange(e.target.value)}
      aria-label="Space" title="Which space you're working in: its own sources, memory and chats">
      {spaces.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
    </select>
  );
}
