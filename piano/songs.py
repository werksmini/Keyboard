"""
Songs for Learn mode. All traditional / public-domain melodies, written in
C major so they stay on the white keys (easy for small hands).

Format: space-separated notes, "C4" = middle C. Add ":2" for a long note,
":0.5" for a short one. Beats only matter for the demo playback.
"""

NOTE_INDEX = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def parse(text: str) -> list[tuple[int, float]]:
    out = []
    for tok in text.split():
        name, _, beats = tok.partition(":")
        letter, octave = name[0], int(name[-1])
        acc = name[1:-1]
        midi = 12 * (octave + 1) + NOTE_INDEX[letter] + acc.count("#") - acc.count("b")
        out.append((midi, float(beats) if beats else 1.0))
    return out


SONGS = [
    {
        "title": "Hot Cross Buns",
        "shape": "circle",
        "notes": parse("E4 D4 C4:2 E4 D4 C4:2 C4:0.5 C4:0.5 C4:0.5 C4:0.5 "
                       "D4:0.5 D4:0.5 D4:0.5 D4:0.5 E4 D4 C4:2"),
    },
    {
        "title": "Mary's Lamb",
        "shape": "square",
        "notes": parse("E4 D4 C4 D4 E4 E4 E4:2 D4 D4 D4:2 E4 G4 G4:2 "
                       "E4 D4 C4 D4 E4 E4 E4 E4 D4 D4 E4 D4 C4:2"),
    },
    {
        "title": "Twinkle",
        "shape": "triangle",
        "notes": parse("C4 C4 G4 G4 A4 A4 G4:2 F4 F4 E4 E4 D4 D4 C4:2 "
                       "G4 G4 F4 F4 E4 E4 D4:2 G4 G4 F4 F4 E4 E4 D4:2 "
                       "C4 C4 G4 G4 A4 A4 G4:2 F4 F4 E4 E4 D4 D4 C4:2"),
    },
    {
        "title": "Ode to Joy",
        "shape": "half",
        "notes": parse("E4 E4 F4 G4 G4 F4 E4 D4 C4 C4 D4 E4 E4:1.5 D4:0.5 D4:2 "
                       "E4 E4 F4 G4 G4 F4 E4 D4 C4 C4 D4 E4 D4:1.5 C4:0.5 C4:2"),
    },
    {
        "title": "Frère Jacques",
        "shape": "diamond",
        "notes": parse("C4 D4 E4 C4 C4 D4 E4 C4 E4 F4 G4:2 E4 F4 G4:2 "
                       "G4:0.5 A4:0.5 G4:0.5 F4:0.5 E4 C4 G4:0.5 A4:0.5 G4:0.5 F4:0.5 E4 C4 "
                       "C4 G3 C4:2 C4 G3 C4:2"),
    },
    {
        "title": "Row Your Boat",
        "shape": "quarter",
        "notes": parse("C4:1.5 C4:1.5 C4 D4:0.5 E4:1.5 E4 D4:0.5 E4 F4:0.5 G4:3 "
                       "C5:0.5 C5:0.5 C5:0.5 G4:0.5 G4:0.5 G4:0.5 E4:0.5 E4:0.5 E4:0.5 "
                       "C4:0.5 C4:0.5 C4:0.5 G4 F4:0.5 E4 D4:0.5 C4:3"),
    },
]
