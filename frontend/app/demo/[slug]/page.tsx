"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { Phone, CheckCircle2, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import styles from "./demo.module.css";

const SUGGESTIONS_BY_SECTOR: Record<string, string[]> = {
  "hôtellerie": [
    "Avez-vous une chambre pour deux personnes vendredi ?",
    "À quelle heure commence le petit-déjeuner ?",
    "Est-ce que vous avez un parking ?",
    "Acceptez-vous les chiens ?",
    "Je vais arriver après 23h, est-ce possible ?",
  ],
};
const DEFAULT_SUGGESTIONS = [
  "Quels sont vos horaires d'ouverture ?",
  "Pouvez-vous m'en dire plus sur vos services ?",
  "Comment puis-je vous contacter ?",
];

export default function PublicDemoPage() {
  const params = useParams();
  const slug = typeof params.slug === "string" ? params.slug : "";

  const [target, setTarget] = useState<{ company_name: string; sector: string } | null>(null);
  const [loading, setLoading] = useState(true);
  const [notFound, setNotFound] = useState(false);
  const [phone, setPhone] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<{ success: boolean; message: string } | null>(null);

  useEffect(() => {
    if (!slug) return;
    api
      .getPublicDemoTarget(slug)
      .then(setTarget)
      .catch(() => setNotFound(true))
      .finally(() => setLoading(false));
  }, [slug]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setResult(null);
    try {
      const res = await api.requestDemoCall(phone.trim(), slug);
      setResult(res);
    } catch (err) {
      setResult({ success: false, message: err instanceof Error ? err.message : "Échec de la demande, réessayez." });
    } finally {
      setSubmitting(false);
    }
  }

  if (loading) {
    return <div className={styles.wrap} />;
  }

  if (notFound || !target) {
    return (
      <div className={styles.wrap}>
        <div className={styles.card}>
          <p className={styles.notFound}>Cette page de démo n&apos;existe pas ou n&apos;est plus disponible.</p>
        </div>
      </div>
    );
  }

  const suggestions = SUGGESTIONS_BY_SECTOR[target.sector] || DEFAULT_SUGGESTIONS;

  return (
    <div className={styles.wrap}>
      <div className={styles.card}>
        <span className={styles.badge}>Démo personnalisée</span>
        <h1 className={styles.title}>Votre réceptionniste IA est prêt</h1>
        <p className={styles.subtitle}>
          {target.company_name} — testez-le comme si vous étiez un client. Entrez votre numéro, vous allez recevoir un
          appel dans quelques instants.
        </p>

        <form onSubmit={handleSubmit}>
          <div className={styles.phoneRow}>
            <input
              type="tel"
              placeholder="+33 6 12 34 56 78"
              required
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              disabled={submitting}
            />
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              <Phone size={14} /> {submitting ? "…" : "Tester"}
            </button>
          </div>
        </form>

        {result && (
          <p className={`${styles.resultMessage} ${result.success ? styles.resultSuccess : styles.resultError}`}>
            {result.success ? <CheckCircle2 size={14} /> : <XCircle size={14} />} {result.message}
          </p>
        )}

        <div className={styles.suggestions}>
          <p className={styles.suggestionsTitle}>Quelques questions à essayer</p>
          <ul>
            {suggestions.map((q) => (
              <li key={q}>{q}</li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
