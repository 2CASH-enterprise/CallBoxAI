"use client";

import { BedDouble, Headphones, Target, PhoneForwarded, Wifi } from "lucide-react";
import styles from "./AvatarUseCases.module.css";

const ITEMS = [
  {
    title: "Hôtellerie",
    text: "Réservations en direct, modification, annulation, confirmation par email et SMS.",
    icon: BedDouble,
    color: "#12B886",
    soft: "#E3F8EF",
    line: "Une chambre pour deux ?",
  },
  {
    title: "Service client",
    text: "Répond aux demandes de niveau 1, transfère à un humain quand c'est nécessaire.",
    icon: Headphones,
    color: "#E8A23D",
    soft: "#FBF0DF",
    line: "Je transfère au service technique.",
  },
  {
    title: "Prospection commerciale",
    text: "Qualifie vos prospects, prend rendez-vous, relance jusqu'à conversion.",
    icon: Target,
    color: "#6E62E5",
    soft: "#EBE9FC",
    line: "Un créneau jeudi vous conviendrait ?",
  },
  {
    title: "Télésecrétariat",
    text: "Décroche au nom de votre entreprise, prend un message clair, transfère au bon service.",
    icon: PhoneForwarded,
    color: "#E0554F",
    soft: "#FBEAE9",
    line: "Je note, il vous rappelle avant 18h.",
  },
  {
    title: "Opérateurs télécom",
    text: "Qualifie, envoie le lien de vérification d'identité, relance jusqu'à activation.",
    icon: Wifi,
    color: "#12B886",
    soft: "#E3F8EF",
    line: "Le lien vient de vous être envoyé.",
  },
];

export function AvatarUseCases() {
  return (
    <div className={styles.grid}>
      {ITEMS.map((item) => (
        <div key={item.title} className={styles.item}>
          <div className={styles.avatarWrap}>
            <span className={styles.ring} style={{ borderColor: item.color }} />
            <span className={styles.avatar} style={{ background: item.soft }}>
              <item.icon size={22} color={item.color} strokeWidth={1.8} />
            </span>
          </div>
          <div className={styles.bubble}>{item.line}</div>
          <div className={styles.title}>{item.title}</div>
          <p className={styles.text}>{item.text}</p>
        </div>
      ))}
    </div>
  );
}
