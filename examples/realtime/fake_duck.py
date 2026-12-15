"""Simulateur de capteurs d'un robot bipède type Open Duck Mini (bibliothèque standard seulement).

Produit deux flux, comme le ferait le robot :
- ``imu`` : accélérations (m/s²), vitesses angulaires (rad/s), roulis et tangage (rad) ;
- ``joints`` : position des 10 articulations des jambes et des 4 de la tête (rad).

Les valeurs suivent une marche réaliste (cycle de pas, balancement latéral, chocs au contact du pied) avec un
bruit gaussien. Le scénario ``mixte`` alterne marche, arrêt et chutes ; chaque mesure porte son état
(``marche``, ``arret``, ``chute``), ce qui permet de fabriquer un dataset étiqueté :

    python fake_duck.py --csv duck.csv --secondes 120 --rate 50

puis de l'importer dans ML Hub et d'entraîner une classification sur la colonne ``etat``.

Pensé pour un Raspberry Pi Zero 2W : pas de numpy, quelques sinus par mesure.
"""
import argparse
import csv
import math
import random

IMU_FIELDS = ["ax", "ay", "az", "gx", "gy", "gz", "roll", "pitch"]
LEG_JOINTS = ["hip_yaw", "hip_roll", "hip_pitch", "knee", "ankle"]
JOINT_FIELDS = ([f"left_{j}" for j in LEG_JOINTS] + [f"right_{j}" for j in LEG_JOINTS]
                + ["neck_pitch", "head_pitch", "head_yaw", "head_roll"])
STREAMS = {"imu": IMU_FIELDS, "joints": JOINT_FIELDS}
G = 9.81


class FakeDuck:
    """Robot simulé. ``step(dt)`` avance de ``dt`` secondes et renvoie ``(etat, {flux: {champ: valeur}})``."""

    def __init__(self, scenario="marche", seed=None, step_hz=1.6, noise=1.0):
        self.scenario = scenario
        self.rng = random.Random(seed)
        self.step_hz = step_hz        # pas par seconde (une jambe)
        self.noise = noise            # multiplicateur du bruit
        self.t = 0.0
        self.phase = 0.0
        self.state = "marche"
        self.state_left = self._duration("marche")
        self.fall = 0.0               # 0 debout → 1 couché
        self.amp = 1.0                # amplitude de la marche (lissée entre marche et arrêt)

    def _duration(self, state):
        if self.scenario == "marche":
            return math.inf
        return {"marche": self.rng.uniform(6, 15), "arret": self.rng.uniform(2, 5),
                "chute": self.rng.uniform(2, 4)}[state]

    def _next_state(self):
        if self.state == "chute":
            return "arret"                                  # le robot est relevé
        if self.state == "arret":
            return "marche"
        return "chute" if self.rng.random() < 0.3 else "arret"

    def _n(self, sigma):
        return self.rng.gauss(0.0, sigma * self.noise)

    def step(self, dt):
        self.t += dt
        self.state_left -= dt
        if self.state_left <= 0:
            self.state = self._next_state()
            self.state_left = self._duration(self.state)
            if self.state != "chute":
                self.fall = 0.0
        target_amp = 1.0 if self.state == "marche" else 0.0
        self.amp += (target_amp - self.amp) * min(1.0, dt * 3)
        if self.state == "chute":
            self.fall = min(1.0, self.fall + dt * 2.5)      # couché en 0,4 s
        self.phase = (self.phase + 2 * math.pi * self.step_hz * dt) % (2 * math.pi)
        return self.state, {"imu": self._imu(), "joints": self._joints()}

    def _imu(self):
        a, p, w = self.amp, self.phase, 2 * math.pi * self.step_hz
        roll = 0.06 * a * math.sin(p) + self._n(0.004)
        pitch = 0.04 + 0.02 * a * math.sin(2 * p) + self._n(0.004)
        gx = 0.06 * a * w * math.cos(p) + self._n(0.01)
        gy = 0.04 * a * w * math.cos(2 * p) + self._n(0.01)
        gz = 0.05 * a * math.sin(p) + self._n(0.01)
        impact = a * max(0.0, math.sin(2 * p)) ** 4 * 2.5    # choc du pied qui touche le sol
        ax = 0.3 * a * math.sin(2 * p) + G * math.sin(pitch) + self._n(0.05)
        ay = -G * math.sin(roll) + self._n(0.05)
        az = G * math.cos(pitch) * math.cos(roll) + impact + self._n(0.05)
        if self.fall:
            f = self.fall
            pitch += f * 1.45                                 # bascule vers l'avant
            gy += (2.5 if f < 1 else 0.0) + self._n(0.2)
            ax = G * math.sin(pitch) + self._n(0.3)
            az = G * math.cos(pitch) + (6.0 if 0.8 < f < 1 else 0.0) + self._n(0.3)
        return {"ax": ax, "ay": ay, "az": az, "gx": gx, "gy": gy, "gz": gz, "roll": roll, "pitch": pitch}

    def _joints(self):
        a, out = self.amp, {}
        for side, offset in (("left", 0.0), ("right", math.pi)):
            p = self.phase + offset
            swing = max(0.0, math.sin(p))                    # jambe levée
            out[f"{side}_hip_yaw"] = self._n(0.005)
            out[f"{side}_hip_roll"] = 0.05 * a * math.sin(p) + self._n(0.005)
            out[f"{side}_hip_pitch"] = 0.35 + 0.25 * a * math.sin(p) + self._n(0.005)
            out[f"{side}_knee"] = -0.7 - 0.45 * a * swing + self._n(0.005)
            out[f"{side}_ankle"] = 0.35 - 0.2 * a * math.sin(p) + self._n(0.005)
        out["neck_pitch"] = 0.2 + self._n(0.003)
        out["head_pitch"] = -0.1 + 0.03 * a * math.sin(2 * self.phase) + self._n(0.003)
        out["head_yaw"] = 0.3 * math.sin(self.t * 0.4) + self._n(0.003)   # regarde autour de lui
        out["head_roll"] = self._n(0.003)
        if self.fall:
            for k in out:                                    # moteurs relâchés, jambes repliées
                out[k] = out[k] * (1 - self.fall) + self._n(0.01)
        return out


def read_real_sensors():
    """À remplacer sur le vrai robot : renvoyer ``{flux: {champ: valeur}}`` avec les mêmes flux que STREAMS."""
    raise SystemExit("Pas de lecture de capteurs réelle : complétez read_real_sensors() dans fake_duck.py, "
                     "ou lancez le script avec --fake.")


def short(data, digits=3, limit=6):
    """Affichage compact d'une mesure : les premières valeurs arrondies."""
    items = [f"{k}={v:.{digits}f}" for k, v in list(data.items())[:limit]]
    more = len(data) - limit
    return " ".join(items) + (f" ... (+{more})" if more > 0 else "")


def main():
    ap = argparse.ArgumentParser(description="Génère un CSV de mesures simulées d'un Open Duck Mini.")
    ap.add_argument("--csv", required=True, help="fichier CSV à écrire")
    ap.add_argument("--secondes", type=float, default=120, help="durée simulée (défaut 120 s)")
    ap.add_argument("--rate", type=float, default=50, help="mesures par seconde (défaut 50)")
    ap.add_argument("--scenario", choices=["marche", "mixte"], default="mixte")
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args()
    duck, dt = FakeDuck(args.scenario, args.seed), 1.0 / args.rate
    counts = {}
    with open(args.csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(IMU_FIELDS + JOINT_FIELDS + ["etat"])
        for _ in range(int(args.secondes * args.rate)):
            state, s = duck.step(dt)
            w.writerow([f"{s['imu'][k]:.5f}" for k in IMU_FIELDS]
                       + [f"{s['joints'][k]:.5f}" for k in JOINT_FIELDS] + [state])
            counts[state] = counts.get(state, 0) + 1
    print(f"{sum(counts.values())} lignes écrites dans {args.csv} :",
          ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))


if __name__ == "__main__":
    main()
