// Status is shown with a glyph and a word, never by colour alone.
const MAP = {
  accepted: ['accepted', '✓', 'Accepted'],
  asked: ['asked', '?', 'Needs decision'],
  rejected: ['rejected', '✕', 'Rejected'],
  reverted: ['reverted', '↺', 'Reverted'],
  running: ['asked', '…', 'Running'],
  waiting: ['asked', '?', 'Waiting for you'],
  paused: ['rejected', '❚❚', 'Paused'],
  completed: ['accepted', '✓', 'Completed'],
  stopped: ['rejected', '■', 'Stopped'],
  failed: ['rejected', '!', 'Failed'],
}

export default function StatusBadge({ status }) {
  const [cls, glyph, label] = MAP[status] || ['rejected', '•', status]
  return <span className={`status ${cls}`}><span aria-hidden="true">{glyph} </span>{label}</span>
}
