import { useEffect, useState } from "react";
import { api } from "./api.js";

// Commentaires d'équipe : ceux de la version ouverte d'abord, puis ceux des autres versions du modèle.
export default function Comments({ card, user }) {
  const [list, setList] = useState(null);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [others, setOthers] = useState(false);

  const load = () => api.comments(card.name).then(setList).catch((e) => setError(e.message));
  useEffect(() => { setError(""); setText(""); load(); }, [card.name, card.version]);

  const act = async (fn) => {
    setError(""); setBusy(true);
    try { await fn(); await load(); } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const add = (e) => {
    e.preventDefault();
    act(async () => { await api.addComment(card.name, card.version, text); setText(""); });
  };
  const mayDelete = (c) => !user || user.role === "admin" || c.username === user.username;

  if (!list) return error ? <p className="error" role="alert">Commentaires indisponibles : {error}</p> : null;
  const mine = list.filter((c) => c.version === card.version);
  const rest = list.filter((c) => c.version !== card.version).reverse();
  const item = (c) => (
    <li key={c.id}>
      <p className="comment-text">{c.text}</p>
      <small className="muted">
        {c.version !== card.version && <>v{c.version} · </>}{c.username || "anonyme"} · {c.created_at.replace("T", " ").slice(0, 16)}
        {mayDelete(c) && <> · <button className="link" disabled={busy}
          onClick={() => window.confirm("Supprimer ce commentaire ?") && act(() => api.deleteComment(c.id))}>supprimer</button></>}
      </small>
    </li>
  );
  return (
    <details className="history comments" open={mine.length > 0}>
      <summary>Commentaires de l’équipe ({mine.length}{rest.length ? ` + ${rest.length} sur d’autres versions` : ""})</summary>
      {mine.length === 0 && <p className="muted">Aucun commentaire sur la v{card.version}.</p>}
      <ul className="comment-list">{mine.map(item)}</ul>
      {rest.length > 0 && (
        <>
          <button className="link" onClick={() => setOthers(!others)} aria-expanded={others}>
            {others ? "Masquer" : "Voir"} les commentaires des autres versions ({rest.length})</button>
          {others && <ul className="comment-list">{rest.map(item)}</ul>}
        </>
      )}
      <form onSubmit={add} className="comment-form">
        <textarea rows={2} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)}
          placeholder={`Une remarque sur la v${card.version} ? (ex. « bon sur les grandes entreprises, à surveiller sur les PME »)`} />
        <button className="ghost" disabled={busy || !text.trim()}>Commenter</button>
      </form>
      {error && <p className="error" role="alert">{error}</p>}
    </details>
  );
}
