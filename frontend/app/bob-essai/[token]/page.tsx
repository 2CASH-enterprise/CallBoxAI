"use client";

/**
 * Page publique d'essai de l'intégration Bob (POST /api/bob/agences/{id}/essai
 * côté backend, voir app/api/routes/bob_integration.py). access_token arrive
 * dans le chemin, call_id/transport/ice_servers en query string — tous les
 * quatre sont nécessaires depuis la migration /v3/create-web-call (SDK 3.x,
 * transport "gateway"). Contrairement à RetellTestCallWidget (réservé au
 * dashboard, authentifié), cette page ne fait AUCUN appel API : elle se
 * contente d'ouvrir la connexion WebRTC avec ce que l'URL contient déjà.
 *
 * Migré le 28/12/2026 vers le SDK 3.x suite au retrait de /v2/create-web-call
 * par Retell. Limitation confirmée dans le code source du SDK 3.0.5 : la voie
 * "serveur mint le jeton, le navigateur rejoint" (la seule possible ici,
 * puisque la clé API ne doit jamais être exposée au navigateur) n'émet plus
 * "agent_start_talking" / "agent_stop_talking" / "update" (transcription) —
 * uniquement call_started/call_ready/call_ended/error/audio. L'indicateur
 * "l'agent parle" et la transcription en direct ont donc été retirés : ce
 * n'est pas un choix, c'est ce que le SDK permet depuis cette migration
 * forcée.
 *
 * Pas de numéro d'appelant ici (essai web) : l'agent doit le demander et le
 * relire avant prendre_rdv/fiche_projet/accord_rappel (règle 7, voir
 * app.core.bob_agent_prompt — "numero_appelant_connu").
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { useParams, useSearchParams } from "next/navigation";
import { RetellWebClient } from "retell-client-js-sdk";
import styles from "./page.module.css";

type CallState = "idle" | "connecting" | "active" | "ended" | "error";

export default function BobEssaiPage() {
  const params = useParams();
  const searchParams = useSearchParams();
  const token = typeof params.token === "string" ? params.token : "";
  const callId = searchParams.get("call_id") || "";
  const transport = searchParams.get("transport") || "gateway";
  const iceServers = useMemo(() => {
    const raw = searchParams.get("ice_servers");
    if (!raw) return undefined;
    try {
      return JSON.parse(raw) as RTCIceServer[];
    } catch {
      return undefined;
    }
  }, [searchParams]);

  const [state, setState] = useState<CallState>("idle");
  const [error, setError] = useState<string | null>(null);
  const clientRef = useRef<RetellWebClient | null>(null);

  useEffect(() => {
    const client = new RetellWebClient();
    clientRef.current = client;

    client.on("call_started", () => setState("active"));
    client.on("call_ended", () => setState("ended"));
    client.on("error", (message: string) => {
      setError(message || "Erreur pendant l'appel.");
      setState("error");
      client.stopCall();
    });

    return () => {
      client.stopCall();
    };
  }, []);

  async function handleStart() {
    if (!token || !callId) {
      setError("Lien d'essai invalide ou incomplet (jeton ou identifiant d'appel manquant).");
      setState("error");
      return;
    }
    setError(null);
    setState("connecting");
    try {
      await clientRef.current?.startCall({
        accessToken: token,
        callId,
        transport: transport === "gateway" ? "gateway" : undefined,
        iceServers,
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Impossible de démarrer l'appel d'essai.");
      setState("error");
    }
  }

  function handleStop() {
    clientRef.current?.stopCall();
    setState("ended");
  }

  if (!token || !callId) {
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
            {state === "active" && "En communication — parlez normalement"}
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
      </div>
    </div>
  );
}
