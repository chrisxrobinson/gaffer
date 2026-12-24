import { useState, type KeyboardEvent } from "react";

/** The prompt box at the foot of the page. While Gaffer works, its button stops it. */
export function Ask({ onAsk, onStop, busy }: { onAsk: (ask: string) => Promise<boolean>; onStop?: () => void; busy: boolean }) {
  const [ask, setAsk] = useState("");
  const send = async () => {
    if (ask.trim() && !busy && !onStop && (await onAsk(ask))) setAsk("");
  };
  const key = (e: KeyboardEvent) => {
    if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return;
    e.preventDefault();
    void send();
  };
  return (
    <form className="ask" onSubmit={(e) => { e.preventDefault(); void send(); }}>
      <textarea aria-label="Ask Gaffer" placeholder="Ask about your team" rows={1} maxLength={2000} value={ask} onChange={(e) => setAsk(e.target.value)} onKeyDown={key} />
      {onStop ? <button type="button" onClick={onStop} disabled={busy}>Stop</button> : <button disabled={busy}>Ask</button>}
    </form>
  );
}
