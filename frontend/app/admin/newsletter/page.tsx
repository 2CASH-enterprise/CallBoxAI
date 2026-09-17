"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Plus, Send, Trash2, Users, FileText } from "lucide-react";
import { useAuth } from "@/lib/AuthContext";
import { api, NewsletterArticle, NewsletterSubscriber } from "@/lib/api";
import { SkeletonRow } from "@/components/Skeleton";
import styles from "./newsletter.module.css";

const STATUS_LABELS: Record<string, string> = { draft: "Brouillon", sent: "Envoyé" };
const SOURCE_LABELS: Record<string, string> = { manual: "Ajouté manuellement", prospecting_import: "Prospection" };

export default function NewsletterPage() {
  const { user } = useAuth();
  const router = useRouter();
  const [tab, setTab] = useState<"articles" | "subscribers">("articles");

  useEffect(() => {
    if (user && !user.is_super_admin) router.replace("/dashboard");
  }, [user, router]);

  if (!user?.is_super_admin) return null;

  return (
    <div>
      <div className={styles.header}>
        <h1 className={styles.title}>Newsletter</h1>
      </div>
      <p className={styles.subtitle}>
        Réservé à votre usage — jamais visible des clients. Chaque envoi inclut un bouton pour tester l&apos;agent
        vocal, et un vrai lien de désabonnement.
      </p>

      <div className={styles.tabBar}>
        <button className={`${styles.tabButton} ${tab === "articles" ? styles.tabButtonActive : ""}`} onClick={() => setTab("articles")}>
          <FileText size={14} /> Articles
        </button>
        <button className={`${styles.tabButton} ${tab === "subscribers" ? styles.tabButtonActive : ""}`} onClick={() => setTab("subscribers")}>
          <Users size={14} /> Abonnés
        </button>
      </div>

      {tab === "articles" ? <ArticlesTab /> : <SubscribersTab />}
    </div>
  );
}

// ---------- Onglet Articles ----------

function ArticlesTab() {
  const [articles, setArticles] = useState<NewsletterArticle[]>([]);
  const [loading, setLoading] = useState(true);
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [ctaText, setCtaText] = useState("Tester l'agent vocal");
  const [ctaUrl, setCtaUrl] = useState("");
  const [creating, setCreating] = useState(false);
  const [sendingId, setSendingId] = useState<string | null>(null);
  const [sendResult, setSendResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  function load() {
    setLoading(true);
    api.listNewsletterArticles().then(setArticles).finally(() => setLoading(false));
  }

  useEffect(load, []);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setCreating(true);
    try {
      await api.createNewsletterArticle({ title, content, cta_text: ctaText, cta_url: ctaUrl.trim() || undefined });
      setTitle("");
      setContent("");
      setCtaUrl("");
      setShowCreateForm(false);
      load();
    } finally {
      setCreating(false);
    }
  }

  async function handleSend(article: NewsletterArticle) {
    const confirmed = window.confirm(
      `Envoyer "${article.title}" à tous les abonnés actifs ? Cette action est irréversible — l'article ne pourra plus être modifié ensuite.`
    );
    if (!confirmed) return;
    setSendingId(article.id);
    setError(null);
    setSendResult(null);
    try {
      const result = await api.sendNewsletterArticle(article.id);
      setSendResult(`Envoyé à ${result.sent} abonné(s)${result.failed > 0 ? `, ${result.failed} échec(s)` : ""}.`);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Échec de l'envoi.");
    } finally {
      setSendingId(null);
    }
  }

  async function handleDelete(article: NewsletterArticle) {
    const confirmed = window.confirm(`Supprimer définitivement "${article.title}" ?`);
    if (!confirmed) return;
    await api.deleteNewsletterArticle(article.id);
    load();
  }

  return (
    <div>
      <button className="btn btn-primary" onClick={() => setShowCreateForm(!showCreateForm)} style={{ marginBottom: 16 }}>
        <Plus size={14} /> Nouvel article
      </button>

      {showCreateForm && (
        <form className={styles.createForm} onSubmit={handleCreate} style={{ flexDirection: "column", alignItems: "stretch" }}>
          <input placeholder="Titre de l'article" required value={title} onChange={(e) => setTitle(e.target.value)} />
          <textarea
            placeholder="Contenu — un saut de ligne double sépare les paragraphes"
            required
            rows={6}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            style={{ border: "1px solid var(--color-line)", borderRadius: "var(--radius-sm)", padding: "8px 10px", fontSize: 13, fontFamily: "inherit" }}
          />
          <div style={{ display: "flex", gap: 8 }}>
            <input placeholder="Texte du bouton" value={ctaText} onChange={(e) => setCtaText(e.target.value)} style={{ flex: 1 }} />
            <input placeholder="URL du bouton (vide = landing page)" value={ctaUrl} onChange={(e) => setCtaUrl(e.target.value)} style={{ flex: 1 }} />
          </div>
          <button type="submit" className="btn btn-primary" disabled={creating} style={{ alignSelf: "flex-start" }}>
            {creating ? "Création…" : "Créer le brouillon"}
          </button>
        </form>
      )}

      {sendResult && <p className={styles.summaryNote}>{sendResult}</p>}
      {error && <p className={styles.errorNote}>{error}</p>}

      <table className={styles.table}>
        <thead>
          <tr>
            <th>Titre</th>
            <th>Statut</th>
            <th>Envoyé le</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {loading ? (
            <><SkeletonRow columns={4} /><SkeletonRow columns={4} /></>
          ) : articles.length === 0 ? (
            <tr><td colSpan={4} className={styles.emptyState}>Aucun article pour l&apos;instant.</td></tr>
          ) : (
            articles.map((a) => (
              <tr key={a.id}>
                <td>{a.title}</td>
                <td><span className={styles.statusTag}>{STATUS_LABELS[a.status] || a.status}</span></td>
                <td className={styles.muted}>
                  {a.sent_at ? new Date(a.sent_at).toLocaleDateString("fr-FR") : "—"}
                  {a.recipients_count && ` (${a.recipients_count} destinataires)`}
                </td>
                <td style={{ display: "flex", gap: 8 }}>
                  {a.status === "draft" && (
                    <button className={styles.smallAction} onClick={() => handleSend(a)} disabled={sendingId === a.id}>
                      <Send size={12} /> {sendingId === a.id ? "Envoi…" : "Envoyer"}
                    </button>
                  )}
                  <button className={styles.smallAction} onClick={() => handleDelete(a)}>
                    <Trash2 size={12} /> Supprimer
                  </button>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}

// ---------- Onglet Abonnés ----------

function SubscribersTab() {
  const [subscribers, setSubscribers] = useState<NewsletterSubscriber[]>([]);
  const [loading, setLoading] = useState(true);
  const [email, setEmail] = useState("");
  const [adding, setAdding] = useState(false);
  const [importing, setImporting] = useState(false);
  const [importSummary, setImportSummary] = useState<string | null>(null);

  function load() {
    setLoading(true);
    api.listNewsletterSubscribers().then(setSubscribers).finally(() => setLoading(false));
  }

  useEffect(load, []);

  async function handleAdd(e: React.FormEvent) {
    e.preventDefault();
    setAdding(true);
    try {
      await api.createNewsletterSubscriber({ email: email.trim() });
      setEmail("");
      load();
    } finally {
      setAdding(false);
    }
  }

  async function handleDelete(subscriber: NewsletterSubscriber) {
    const confirmed = window.confirm(`Retirer ${subscriber.email} de la newsletter ?`);
    if (!confirmed) return;
    await api.deleteNewsletterSubscriber(subscriber.id);
    load();
  }

  async function handleImport() {
    setImporting(true);
    setImportSummary(null);
    try {
      const result = await api.importNewsletterSubscribersFromProspecting();
      setImportSummary(
        `${result.added} nouvelle(s) adresse(s) ajoutée(s), ${result.already_present} déjà présente(s), ${result.skipped_no_email} cible(s) sans email.`
      );
      load();
    } finally {
      setImporting(false);
    }
  }

  return (
    <div>
      <div className={styles.actionsBar}>
        <form onSubmit={handleAdd} style={{ display: "flex", gap: 8 }}>
          <input placeholder="email@exemple.fr" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          <button type="submit" className="btn btn-ghost" disabled={adding}>
            <Plus size={14} /> Ajouter
          </button>
        </form>
        <button className="btn btn-primary" onClick={handleImport} disabled={importing}>
          {importing ? "Import…" : "Importer depuis la prospection"}
        </button>
      </div>
      {importSummary && <p className={styles.summaryNote}>{importSummary}</p>}
      <p className={styles.hint}>
        L&apos;import récupère les adresses déjà connues parmi vos cibles de prospection — un geste explicite, jamais
        automatique, puisqu&apos;elles ont été collectées pour un autre objectif au départ.
      </p>

      <table className={styles.table}>
        <thead>
          <tr>
            <th>Email</th>
            <th>Source</th>
            <th>Statut</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {loading ? (
            <><SkeletonRow columns={4} /><SkeletonRow columns={4} /></>
          ) : subscribers.length === 0 ? (
            <tr><td colSpan={4} className={styles.emptyState}>Aucun abonné pour l&apos;instant.</td></tr>
          ) : (
            subscribers.map((s) => (
              <tr key={s.id}>
                <td>{s.email}</td>
                <td className={styles.muted}>{SOURCE_LABELS[s.source || ""] || s.source || "—"}</td>
                <td>
                  <span className={styles.statusTag} style={!s.is_active ? { color: "var(--color-red)" } : undefined}>
                    {s.is_active ? "Actif" : "Désabonné"}
                  </span>
                </td>
                <td>
                  <button className={styles.smallAction} onClick={() => handleDelete(s)}>
                    <Trash2 size={12} /> Retirer
                  </button>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
