// Animated human avatars for Perfect Crew (24 distinct faces × 6 in-place work habits).
// Drawn in a shared 200×232 coordinate space with warm hand-drawn ink outlines matching the scenes.
(() => {
  const INK = "#28252c";
  const SKIN = "var(--skin)";
  const HAIR = "var(--hair)";
  const SHIRT = "var(--shirt)";
  const ACCENT = "var(--accent)";
  const PAPER = "#fff4d6";
  const SHADE = "#431c341f";

  const path = (d, fill, stroke = INK, width = 3) =>
    `<path d="${d}" fill="${fill}" stroke="${stroke}" stroke-width="${width}"/>`;
  const line = (d, width = 3, color = INK) => path(d, "none", color, width);
  const oval = (x, y, rx, ry, fill, stroke = "none", width = 3) =>
    `<ellipse cx="${x}" cy="${y}" rx="${rx}" ry="${ry}" fill="${fill}" stroke="${stroke}" stroke-width="${width}"/>`;
  const group = (name, shapes) => `<g class="${name}">${shapes}</g>`;
  const turn = (deg, x, y, shapes) => `<g transform="rotate(${deg} ${x} ${y})">${shapes}</g>`;

  const HABITS = ["type", "write", "sip", "sketch", "photo", "read"];

  const FACES = [
    ["Tousled hair & stubble",      "#e9a46e", "#302d37", "wave",   "stubble",          "#37698b", "#f4ac33"],
    ["High bun & gold hoops",       "#ad6040", "#33252a", "bun",    "hoops",            "#efab31", "#ae4130"],
    ["Silver hair & glasses",       "#f2ac79", "#e4dccb", "part",   "glasses moustache","#397563", "#e96140"],
    ["Red bob & freckles",          "#ffbf8c", "#b94528", "bob",    "freckles",         "#607d6d", "#f3b53d"],
    ["Dark curls & glasses",        "#945039", "#30232b", "curl",   "beard glasses",    "#ba4935", "#ffd269"],
    ["Dark fringe & hoops",         "#ffbd8a", "#282735", "fringe", "hoops",            "#7a68a1", "#ed825b"],
    ["Blond waves & glasses",       "#fec28e", "#e99b40", "wave",   "glasses",          "#d96c3f", "#315774"],
    ["Short curls & moustache",     "#8b452f", "#34242c", "curl",   "moustache",        "#29928d", "#ffb841"],
    ["Silver bob & hoops",          "#cf8055", "#ebdfca", "bob",    "hoops",            "#96414c", "#ffcc64"],
    ["Topknot & beard",             "#d08753", "#302834", "knot",   "beard",            "#49658c", "#ee793c"],
    ["Auburn fringe & glasses",     "#fbc199", "#983d2c", "fringe", "glasses",          "#dd9040", "#475371"],
    ["Side part & moustache",       "#c77350", "#27242c", "part",   "moustache",        "#4d7160", "#ef7646"],
    ["Pompadour & goatee",          "#c67751", "#27334b", "pomp",   "goatee",           "#ab4239", "#7ed9ca"],
    ["Twin buns & hoops",           "#81472f", "#322230", "bun",    "twins hoops",      "#7564a3", "#ffc24c"],
    ["Silver beard & glasses",      "#bc7855", "#fff1d4", "bald",   "beard glasses",    "#427483", "#ff9352"],
    ["Plum pixie & cat-eye",        "#ffbf95", "#772550", "pixie",  "cat glasses",      "#218380", "#ed7065"],
    ["Teal turban & beard",         "#ae603f", "#30232c", "knot",   "turban beard",     "#df743e", "#ffc458"],
    ["Braids & headband",           "#eea76a", "#502c2b", "part",   "braids freckles",  "#ad4653", "#ffc04c"],
    ["Red beanie & moustache",      "#ffc195", "#b04e2a", "knot",   "beanie moustache", "#38658c", "#f0583f"],
    ["Afro & gold glasses",         "#8e4c33", "#35252c", "afro",   "gold glasses",     "#ae492f", "#ffcd55"],
    ["Silver quiff & stubble",      "#de9162", "#e7e3d8", "pomp",   "stubble",          "#495282", "#f98665"],
    ["Ponytail & coral ribbon",     "#f7b27e", "#813729", "bun",    "pony hoops",       "#5a806a", "#f46c52"],
    ["Sun hat & moustache",         "#be7047", "#39222b", "knot",   "hat moustache",    "#90385b", "#feb757"],
    ["Copper curls & head scarf",   "#ffcca2", "#c65b31", "curl",   "scarf freckles",   "#278579", "#ffd56a"],
  ].map(([label, tone, locks, cut, details, cloth, trim]) => ({
    label, tone, locks, cut, details, cloth, trim,
  }));

  function headwear(details) {
    const has = (key) => details.includes(key);
    if (has("twins")) {
      return [49, 125]
        .map((x) => oval(x, 27, 22, 22, HAIR, INK) + oval(x - 5, 18, 8, 4, "#ffffff26"))
        .join("");
    }
    if (has("pony")) {
      return (
        path("M50 36Q6 6 15 66Q19 94 7 94Q38 109 40 67L53 50Z", HAIR) +
        path("M46 45Q15 47 26 26Q34 23 46 35Q51 9 61 16Q72 26 46 45L32 70L27 63Z", "#fa694d")
      );
    }
    if (has("braids")) {
      return (
        [44, 133]
          .map(
            (x) =>
              [64, 78, 92, 106].map((y) => oval(x, y, 9, 10, HAIR, INK, 2)).join("") +
              oval(x, 112, 9, 4, "#ffc63f", INK, 2)
          )
          .join("") + line("M51 58Q47 11 98 21Q124 26 130 48", 8, "#ffbf36")
      );
    }
    if (has("turban")) {
      return (
        path("M43 70Q16 15 87 9Q147 7 134 62Q119 52 97 43Q77 59 43 70Z", "#19857f") +
        line("M39 51Q110 -3 133 34M41 60Q88 27 115 29M99 43L118 34", 3, "#103e4e") +
        line("M51 34L73 22M59 43L85 30", 4, "#60c4ad")
      );
    }
    if (has("beanie")) {
      return (
        path("M42 48Q30 7 83 6Q130 4 134 46Z", "#cc4733") +
        path("M37 47Q75 29 136 39L137 57Q87 46 40 66Z", "#f35939") +
        line("M50 48l2 9m9 -13l2 9m8 -11l2 9m9 -12l2 10M55 34q1 -14 12 -19M82 29l3 -15", 3, "#a8342c") +
        path("M111 39L127 41L126 53L110 52Z", PAPER, INK, 2)
      );
    }
    if (has("hat")) {
      return (
        path("M45 44L56 11Q66 7 83 14Q120 4 123 16L133 44Z", "#e7a558") +
        path("M48 33Q86 26 129 33L133 45H44Z", "#92383b") +
        path("M21 53Q19 37 83 37Q156 35 158 49Q158 55 140 55Q93 46 41 60Q21 63 21 53Z", "#ffcc76")
      );
    }
    if (has("scarf")) {
      return (
        path("M41 53Q79 26 131 39L135 52Q78 41 44 66Z", "#319682") +
        path("M48 51Q12 56 21 37Q33 31 44 44Q27 19 47 23Q58 25 48 51Z", "#43b29b")
      );
    }
    return "";
  }

  const HAIR_STYLES = {
    bald:   "M48 77C28 5 135 -5 129 61Q97 41 48 77Z",
    pomp:   "M44 74Q27 34 54 29C43 1 83 17 104 8C148 -7 155 44 120 49Q95 55 70 40L61 72Z",
    pixie:  "M43 75Q30 32 64 21Q90 12 104 22Q136 12 143 41L127 37L133 53L112 39Q98 59 67 57L76 47L58 77Z",
    afro:   "M46 81Q21 81 24 59Q5 39 30 27Q34 8 56 13Q66 -2 83 8Q109 -3 120 15Q150 8 146 34Q164 50 134 69L119 50Q109 60 99 47Q84 60 69 50L58 80Z",
    wave:   "M48 74Q34 68 44 52Q31 33 53 29Q53 10 77 16Q94 3 109 19Q133 12 131 34Q151 48 127 57L122 44Q118 57 99 53L103 44Q86 61 63 52L60 73Z",
    part:   "M48 74Q31 40 55 29Q67 10 100 17Q119 24 135 15Q148 42 114 49Q96 54 76 42L62 72Z",
    bun:    "M48 73Q28 57 48 37Q56 18 90 19Q131 17 134 56Q113 57 89 36Q82 52 65 56L59 73Z",
    knot:   "M47 77Q34 38 66 24Q110 7 131 48Q91 35 74 46Q64 49 61 74Z",
    curl:   "M45 74Q31 67 38 55Q25 37 42 31Q44 13 64 19Q81 1 96 17Q118 6 124 23Q142 22 137 39Q149 56 126 55L118 48Q107 61 93 48Q82 57 68 48L60 76Z",
    bob:    "M44 88Q25 50 55 29Q78 6 115 25Q136 38 132 59Q107 58 91 39Q77 58 61 60Q68 89 49 106Z",
    fringe: "M43 92Q27 22 84 19Q137 14 135 59L111 58L105 47L103 59L70 59L65 49L59 92Z",
  };

  function head(idx, habit) {
    const { cut, details } = FACES[idx];
    const has = (s) => details.includes(s);
    const wear = headwear(details);
    const longHair = cut === "fringe" || cut === "bob";
    const tied = !wear && (cut === "bun" || cut === "knot");

    const behind =
      cut === "bald"
        ? ""
        : longHair
          ? path("M44 57Q46 21 88 21Q134 18 134 63L141 107Q87 124 36 107Z", HAIR)
          : oval(87, 56, 44, 38, HAIR, INK);

    const bun = tied
      ? group(
          "tuft",
          path("M53 37C33 35 31 17 44 14C44 1 65 1 69 9C86 5 93 25 78 35Z", HAIR) +
            line("M48 23Q46 17 57 15M65 11Q77 13 72 20", 3, "#ffffff35") +
            line("M51 32Q65 24 78 31", 6, ACCENT)
        )
      : "";

    const expressive = idx % 3 === 0;
    const eyes = [81, 115]
      .map((x) => oval(x, 73, 6, 5, PAPER) + oval(x + 1, 73, 3.8, 4.9, INK) + oval(x + 2, 71, 1.3, 1.3, "white"))
      .join("");

    const frame = has("gold") ? "#ffcc51" : has("cat") ? "#ab2147" : INK;
    const glasses = has("glasses")
      ? line("M55 67L66 70M95 70Q98 67 101 70M128 69L133 67", 4, frame) +
        (has("cat")
          ? path("M62 62Q88 63 95 69Q96 87 80 84Q67 84 62 62ZM101 69Q108 63 134 62Q129 84 116 84Q100 87 101 69Z", "#ffffff1f", frame, 4)
          : [81, 115]
              .map((x) => oval(x, 72, 14, 13, "#ffffff10", frame, 4) + line(`M${x - 9} 69l4 -5`, 2.5, "#ffffffbd"))
              .join(""))
      : "";

    const beard = has("beard")
      ? path("M59 74Q68 93 92 85Q108 80 126 86Q124 111 101 111Q65 113 59 74", HAIR)
      : "";

    const facial = has("goatee")
      ? path("M86 97Q103 102 113 95Q112 114 99 112Q88 111 86 97Z", HAIR)
      : has("moustache")
        ? path("M100 83C90 77 84 90 76 87Q82 99 100 89Q115 98 123 86Q117 90 109 83Q104 80 100 83", HAIR, INK, 2)
        : has("stubble")
          ? line("M72 92l-1 2m6 0v2m5 0v2m6 0v1m19 -1l2 -2m4 -1l2 -2", 1.7, "#643e35")
          : has("freckles")
            ? line("M70 82h.1m5 -3h.2m4 4h.1m38 -2h.1m5 -2h.1", 2.5, "#ab572d")
            : "";

    const phones =
      habit === "type"
        ? line("M42 67C32 4 127 -7 133 60", 10) +
          line("M42 67C32 4 127 -7 133 60", 4.5, ACCENT) +
          oval(49, 74, 15, 20, ACCENT, INK, 4) +
          oval(45, 74, 9, 14, "#343442", INK) +
          line("M42 67v7", 3, "#fff7e982")
        : "";

    const ear =
      oval(54, 77, 10, 11, SKIN, INK) +
      line("M50 77q3 -6 7 1", 2.5, "#823b32") +
      (has("hoops") ? oval(52, 90, 5, 7, "none", "#fbc847", 4) : "");

    return group(
      "nod",
      group(
        "attention",
        behind +
          bun +
          path("M53 65Q53 31 91 31Q128 30 129 62L130 79Q129 104 96 104Q56 104 53 74Z", SKIN) +
          path("M56 67Q63 97 101 100L113 101Q64 114 55 78", SHADE, "none") +
          (cut === "bald"
            ? path(HAIR_STYLES.bald, SKIN, "none") + line("M53 66C36 10 131 0 129 62")
            : path(HAIR_STYLES[cut], HAIR)) +
          line("M58 34q9 -10 26 -10m7 0l5 1", 4, "#ffffff29") +
          wear +
          ear +
          oval(73, 82, 8, 4, "#ee584754") +
          oval(120, 81, 7, 4, "#ee584754") +
          group(
            "brows",
            line(
              expressive
                ? "M72 63q8 -9 15 -4M108 63q7 -4 13 -1"
                : "M73 62q7 -5 13 -1M108 61q7 -4 12 0",
              idx % 2 ? 3 : 4.5
            )
          ) +
          group("blink", group("gaze", eyes)) +
          glasses +
          beard +
          line(idx % 2 ? "M98 79q5 4 8 -1" : "M99 71l6 8 -7 2", 2.4, "#783529") +
          group(
            "mouth",
            expressive
              ? path("M89 88Q99 92 110 86Q105 101 94 94Z", PAPER, INK, 2.4)
              : line(
                  idx % 2 ? "M92 89Q99 96 108 88" : "M96 92Q105 93 108 88",
                  2.8,
                  has("beard") && cut !== "bald" ? PAPER : INK
                )
          ) +
          facial +
          phones
      )
    );
  }

  function legs(habit) {
    const seated = habit === "type" || habit === "read" || habit === "sip";
    const books = ["#ac4734", "#efbc54", "#44736c"]
      .map((color, i) => {
        const y = 215 - 20 * i;
        const x = 19 + [2, 11, 0][i];
        return (
          path(`M${x + 94} ${y - 8}h-93q-12 9 0 18h93Z`, color) +
          path(`M${x + 49} ${y - 5}h45v12h-45q-6 -6 0 -12`, PAPER, INK, 2) +
          line(`M${x + 8} ${y - 3}v8m6 -8v8`, 2, PAPER)
        );
      })
      .join("");

    const chair =
      habit === "sip"
        ? books
        : path("M24 216Q10 204 29 170Q46 145 98 155Q126 157 133 201Q138 222 98 224H50Q36 224 24 216Z", "#b65837") +
          path("M24 192Q21 220 96 206L110 222L53 223Q16 225 24 192", SHADE, "none") +
          line("M32 204Q22 183 54 166M40 214Q33 193 62 176", 2, "#f7995c");

    const foot = (x, y) =>
      `<g transform="translate(${x} ${y})">` +
      path("M-9 -15h16v20h-16Z", PAPER) +
      line("M-8 -9H6M-8 -4H6", 3, ACCENT) +
      path("M-10 0Q-4 3 7 -1Q28 0 28 12H-12Z", PAPER) +
      line("M-10 9H26M9 0l-3 4m9 -2 -2 3", 2) +
      "</g>";

    if (seated) {
      return (
        chair +
        path("M65 151L134 150Q150 150 151 165L155 198L130 201L120 175H80Z", "#2b384e") +
        foot(143, 211) +
        path("M55 152L98 150Q121 150 119 169L113 197L84 196L86 180Q46 183 55 152Z", "#404c63") +
        line("M87 189l27 2M132 194l20 -2", 4, "#728096") +
        group("swing", foot(98, 214))
      );
    }
    return (
      path("M60 151H116L130 207L100 211L87 176L80 211L50 207Z", "#38465d") +
      line("M86 174l2 -9M55 201l23 3m23 0 24 -4", 4, "#657489") +
      foot(113, 214) +
      group("tap", foot(63, 214))
    );
  }

  const arm = (d) => line(d, 23) + line(d, 17, SHIRT);
  const hand = (x, y) => oval(x, y, 10, 8, SKIN, INK);

  function accessories(habit) {
    const sleeve = arm("M116 119Q128 128 123 146");
    if (habit === "type") {
      return (
        sleeve +
        group("music", line("M27 51V35L13 38V54", 3.5) + oval(9, 54, 6, 4, INK) + oval(23, 51, 6, 4, INK)) +
        path("M72 147H165V154H75Z", "#abb5bb") +
        group("key-b", hand(119, 141)) +
        group("key-a", arm("M65 121Q46 153 94 142") + hand(98, 141)) +
        path("M107 153L122 111Q123 108 129 108H178Q183 108 181 114L166 153Z", "#b2cccf") +
        line("M112 149L126 113H174", 2, "#e6f5ee") +
        oval(145, 131, 6, 6, PAPER)
      );
    }
    if (habit === "sip") {
      return (
        arm("M62 118Q52 144 73 152") +
        hand(76, 151) +
        group("lift-mug", arm("M116 117Q136 154 149 129")) +
        group(
          "coffee",
          group("steam", line("M125 109q-5 -5 0 -12t0 -11m9 19q6 -5 1 -11", 3, "#fffbeb")) +
            oval(148, 127, 10, 8, "none", INK, 7) +
            oval(148, 127, 10, 8, "none", PAPER, 3) +
            path("M107 114H143Q144 142 132 143H118Q106 142 107 114", ACCENT) +
            oval(125, 114, 18, 4.5, "#613d2d", INK, 2) +
            line("M114 122l2 8", 3, "#ffffffaa") +
            hand(153, 132)
        )
      );
    }
    if (habit === "photo") {
      return (
        line("M69 108L81 143H129L114 106", 5) +
        group("near-arm", arm("M65 116Q40 112 74 136")) +
        group("far-arm", arm("M120 118Q153 125 138 138")) +
        group(
          "camera",
          path("M74 121H92L99 113H117L122 121H138V151H74Z", "#414553") +
            line("M78 126h55", 6, "#cccabb") +
            oval(111, 136, 16, 16, "#828892", INK) +
            oval(111, 136, 11, 11, "#234052", INK) +
            oval(107, 132, 4, 4, "#b0e6e6") +
            hand(73, 136) +
            hand(139, 140) +
            group("flash", path("M132 124L137 103L141 119L158 112L146 128L157 139L140 136L132 150L130 134L114 132Z", "#fff9bf", "none"))
        )
      );
    }
    if (habit === "read") {
      return (
        sleeve +
        arm("M65 116Q47 137 67 146") +
        path("M65 118L104 127L147 118V154L104 164L65 153Z", ACCENT) +
        path("M70 111Q93 111 104 123Q118 111 142 111V119L104 130L70 119Z", PAPER) +
        line("M104 130v32M77 130l17 5", 2) +
        group("page", path("M104 126Q117 111 138 109V119L104 130Z", PAPER, INK, 2)) +
        hand(66, 144) +
        hand(146, 143)
      );
    }
    const sketch = habit === "sketch";
    return (
      sleeve +
      path("M78 158L122 115L167 121L130 166Z", ACCENT) +
      path("M80 153L122 110L165 116L129 160Z", PAPER) +
      line("M119 122l27 4m-34 3 28 4", 2, "#a4937c") +
      group(sketch ? "rub-out" : "pen-line", line("M104 136l25 4m-30 2 22 4", 2.8, "#574958")) +
      hand(142, 149) +
      group(
        sketch ? "erase" : "scribble",
        arm("M64 123Q47 157 93 135") +
          (sketch
            ? turn(-12, 105, 137, path("M90 128h25v16H90Z", "#f78c82") + line("M102 130v12", 4, PAPER))
            : path("M77 100L83 97L111 142L112 150L104 145Z", "#294252") + line("M85 106l4 -2", 4, "#f7bc46")) +
          hand(94, 133)
      ) +
      (sketch ? line("M57 113l22 20", 4, "#ffce59") : "")
    );
  }

  function renderAvatar(avatarId, status = "active", closeUp = false) {
    const idx = ((Number(avatarId) || 0) % FACES.length + FACES.length) % FACES.length;
    const habit = HABITS[idx % HABITS.length];
    const { tone, locks, cloth, trim } = FACES[idx];
    const mirror = habit === "sip" || habit === "photo" || (idx >= 6 && habit === "write");
    const jacket = habit === "type" || habit === "photo";
    const speed = status === "working" ? 0.64 : 1;

    const body =
      path("M55 153Q50 108 75 103H108Q128 106 123 155Q92 165 55 153Z", SHIRT) +
      path("M57 152L68 118Q66 152 121 151L120 156Q84 163 57 152", SHADE, "none") +
      (jacket
        ? path("M75 106L93 158H112L110 104", PAPER) + line("M70 111l5 12 -4 4 13 18", 2)
        : line("M78 108Q92 122 105 108", 4, ACCENT)) +
      path("M79 94V108Q89 118 103 107V94", SKIN);

    const art = legs(habit) + group("breathe", body + head(idx, habit) + accessories(habit));
    const viewBox = closeUp ? "13 -12 174 174" : "0 0 200 232";
    const style =
      `--skin:${tone};--hair:${locks};--shirt:${cloth};--accent:${trim};` +
      `--phase:-${(idx * 0.59).toFixed(2)}s;--tempo:${(4 + (idx % 5) * 0.53).toFixed(2)}s;--speed:${speed}`;

    return `<svg class="avatar-svg${status === "working" ? " is-working" : ""}" xmlns="http://www.w3.org/2000/svg" viewBox="${viewBox}" stroke-linecap="round" stroke-linejoin="round" style="${style}">` +
      `${mirror ? `<g transform="translate(200 0) scale(-1 1)">${art}</g>` : art}</svg>`;
  }

  window.AVATAR_COUNT = FACES.length;
  window.AVATAR_LABELS = FACES.map((f) => f.label);
  window.renderAvatar = renderAvatar;
})();
