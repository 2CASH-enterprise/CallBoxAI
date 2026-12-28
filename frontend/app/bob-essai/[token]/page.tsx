"use client";

/**
 * Page publique d'essai de l'intégration Bob (POST /api/bob/agences/{id}/essai
 * côté backend, voir app/api/routes/bob_integration.py). Le jeton (access_token
 * Retell) arrive déjà prêt dans l'URL — contrairement à RetellTestCallWidget
 * (réservé au dashboard, authentifié), cette page ne fait AUCUN appel API :
 * elle se contente d'ouvrir la connexion WebRTC avec le jeton reçu.
 *
 * Pas de numéro d'appelant ici (essai web) : l'agent doit le demander et le
 * relire avant prendre_rdv/fiche_projet/accord_rappel (règle 7, voir
 * app.core.bob_agent_prompt — "numero_appelant_connu").
 */
import { useEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import { RetellWebClient } from "retell-client-js-sdk";
import styles from "./page.module.css";

interface TranscriptTurn {
  role: string;
  content: string;
}

type CallState = "idle" | "connecting" | "active" | "ended" | "error";

export default function BobEssaiPage() {
  const params = useParams();
  const token = typeof params.token === "string" ? params.token : "";

  const [state, setState] = useState<CallState>("idle");
  const [error, setError] = useState<string | null>(null);
  const [transcript, setTranscript] = useState<TranscriptTurn[]>([]);
  const [agentTalking, setAgentTalking] = useState(false);
  const clientRef = useRef<RetellWebClient | null>(null);

  useEffect(() => {
    const client = new RetellWebClient();
    clientRef.current = client;

    client.on("call_started", () => setState("active"));
    client.on("call_ended", () => setState("ended"));
    client.on("agent_start_talking", () => setAgentTalking(true));
    client.on("agent_stop_talking", () => setAgentTalking(false));
    client.on("error", (message: string) => {
      setError(message || "Erreur pendant l'appel.");
      setState("error");
      client.stopCall();
    });
    client.on("update", (payload: { transcript?: TranscriptTurn[] }) => {
      if (payload.transcript) setTranscript(payload.transcript);
    });

    return () => {
      client.stopCall();
    };
  }, []);

  async function handleStart() {
    if (!token) {
      setError("Lien d'essai invalide (jeton manquant).");
      setState("error");
      return;
    }
    setError(null);
    setState("connecting");
    try {
      await clientRef.current?.startCall({ accessToken: token });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Impossible de démarrer l'appel d'essai.");
      setState("error");
    }
  }

  function handleStop() {
    clientRef.current?.stopCall();
    setState("ended");
  }

  if (!token) {
    return (
      <div className={styles.wrap}>
        <div className={styles.card}>
          <p className={styles.notFound}>Ce lien d&apos;essai est invalide ou incomplet.</p>
        </div>
      </div>
    );
  }

  return (
    <div className={styles.wrap}>
      <div className={styles.card}>
        <span className={styles.badge}>Essai — intégration Bob</span>
        <h1 className={styles.title}>Testez l&apos;agent téléphonique</h1>
        <p className={styles.subtitle}>
          Appel via votre micro/haut-parleur, directement dans ce navigateur — aucun numéro de
          téléphone, aucune ligne réelle pour ce test. Ce lien est à usage personnel et expire
          rapidement.
        </p>

        {error && <div className={styles.error}>{error}</div>}

        <div className={styles.statusRow}>
          <span className={`${styles.statusDot} ${state === "active" ? styles.statusDotActive : ""}`} />
          <span>
            {state === "idle" && "Prêt à démarrer"}
            {state === "connecting" && "Connexion en cours…"}
            {state === "active" && (agentTalking ? "L'agent parle…" : "En écoute — parlez maintenant")}
            {state === "ended" && "Appel terminé"}
            {state === "error" && "Erreur"}
          </span>
        </div>

        {state === "active" && (
          <p className={styles.speakHint}>
            Il n&apos;y a pas de bouton pour répondre : parlez simplement dans votre micro, comme un
            appel téléphonique normal. Si votre navigateur demande l&apos;autorisation d&apos;utiliser
            le micro, acceptez-la. Numéro masqué pour ce test : l&apos;agent doit vous le demander
            avant de prendre un rendez-vous ou d&apos;enregistrer votre projet — c&apos;est normal,
            c&apos;est justement ce que ce test vérifie.
          </p>
        )}

        <div className={styles.actions}>
          {state === "idle" || state === "ended" || state === "error" ? (
            <button className={styles.startButton} onClick={handleStart}>
              {state === "idle" ? "Démarrer l'appel d'essai" : "Relancer"}
            </button>
          ) : (
            <button className={styles.stopButton} onClick={handleStop} disabled={state === "connecting"}>
              Terminer l&apos;appel
            </button>
          )}
        </div>

        {transcript.length > 0 && (
          <div className={styles.transcript}>
            {transcript.map((turn, i) => (
              <div key={i} className={styles.transcriptLine}>
                <strong>{turn.role === "agent" ? "Agent" : "Vous"} : </strong>
                {turn.content}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
