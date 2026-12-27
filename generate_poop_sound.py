import os
import json
import hashlib
import numpy as np
import soundfile as sf

def create_poop_sound():
    sr = 44100
    duration = 0.85
    total_samples = int(sr * duration)
    mixed = np.zeros(total_samples, dtype=np.float32)

    # 1. Load base sound assets from .cache/assetdata
    d = json.load(open(r'.cache/assetdata/47/3f0239dd71d5306c605850c96c94005082ae080d72621a5fe0e43120ac57f9'))

    def load_sound(name):
        h = d['e']['audio/' + name]['a.ogg']['h']
        p = os.path.join('.cache/assetdata', h[:2], h[2:])
        data, _ = sf.read(p)
        return data.astype(np.float32)

    cork_pop = load_sound('cork_pop2')
    splatter = load_sound('splatter')
    sticky = load_sound('sticky_impact')
    pop01 = load_sound('pop01')

    # Component A: Goofy Comedic Pop / Plop (t=0.0)
    # Pitch down cork pop slightly for a heavier "plop"
    # Cork pop has punchy transient
    pop_len = min(len(cork_pop), total_samples)
    mixed[:pop_len] += cork_pop[:pop_len] * 0.95

    # Also layer pop01 slightly offset for a comedic double-bubble pop
    bubble_offset = int(0.015 * sr)
    p_len = min(len(pop01), total_samples - bubble_offset)
    mixed[bubble_offset:bubble_offset + p_len] += pop01[:p_len] * 0.65

    # Component B: Wet juicy Splat & Squish (t=0.03s)
    splat_offset = int(0.025 * sr)
    s_len = min(len(splatter), total_samples - splat_offset)
    mixed[splat_offset:splat_offset + s_len] += splatter[:s_len] * 1.05

    # Sticky squish body
    st_len = min(len(sticky), total_samples - splat_offset)
    mixed[splat_offset:splat_offset + st_len] += sticky[:st_len] * 0.70

    # Component C: Short comedic cartoon pitch-drop / raspberry wobble (t=0.0 to 0.28s)
    t_fart = np.linspace(0, 0.28, int(0.28 * sr), endpoint=False)
    # Frequency drops from 125 Hz down to 50 Hz with vibrant comedic vibrato
    f_inst = 125.0 * np.exp(-t_fart * 4.0) + 50.0 + 8.0 * np.sin(2 * np.pi * 32.0 * t_fart)
    phase = 2 * np.pi * np.cumsum(f_inst) / sr
    # Rich comedic buzz waveform (fundamental + 2nd, 3rd, 4th, 5th harmonics)
    fart_wave = (
        0.55 * np.sin(phase) +
        0.35 * np.sin(2 * phase) +
        0.25 * np.sin(3 * phase) +
        0.18 * np.sin(4 * phase) +
        0.10 * np.sin(5 * phase)
    )
    # Asymmetric distortion for squelchy buzz
    fart_wave = np.clip(fart_wave * 1.5, -0.9, 0.9)
    # Envelope: fast attack (5ms), sustain, exponential decay
    env = np.ones_like(t_fart)
    attack_samples = int(0.008 * sr)
    env[:attack_samples] = np.linspace(0, 1, attack_samples)
    env[attack_samples:] = np.exp(-t_fart[attack_samples:] * 12.0)
    fart_component = fart_wave * env * 0.42

    # Add fart/bloop component starting right at impact
    f_offset = int(0.01 * sr)
    f_len = min(len(fart_component), total_samples - f_offset)
    mixed[f_offset:f_offset + f_len] += fart_component[:f_len]

    # Smooth fade out at the end
    fade_len = int(0.12 * sr)
    fade = np.linspace(1, 0, fade_len)
    mixed[-fade_len:] *= fade

    # Normalize to avoid clipping, peak at -0.5 dB (~0.94)
    peak = np.max(np.abs(mixed))
    if peak > 0:
        mixed = (mixed / peak) * 0.92

    output_path = 'poop_explode.ogg'
    sf.write(output_path, mixed, sr, format='OGG', subtype='VORBIS')
    file_size = os.path.getsize(output_path)
    file_bytes = open(output_path, 'rb').read()
    sha256 = hashlib.sha256(file_bytes).hexdigest()

    print(f"Generated {output_path}: {file_size} bytes, SHA256: {sha256}")
    return sha256, file_size, file_bytes

if __name__ == '__main__':
    create_poop_sound()
