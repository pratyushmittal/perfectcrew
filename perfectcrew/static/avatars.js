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
    ["Party glam & cocktail",       "#eba474", "#271b24", "glam",   "hoops lips lashes star",  "#c8274b", "#ffd15c", "party"],
    ["Beach bikini & shades",       "#d98d59", "#e8a642", "glam",   "shades flower lips lashes", "#13a8a0", "#ff6b6b", "bikini"],
    ["Bombshell fitness coach",     "#c8794d", "#2a1e26", "bun",    "pony headband hoops lips lashes", "#e63e52", "#ffcf56", "dumbbell"],
  ].map(([label, tone, locks, cut, details, cloth, trim, customHabit]) => ({
    label, tone, locks, cut, details, cloth, trim, customHabit: customHabit || null,
  }));

  function headwear(details) {
    const has = (key) => details.includes(key);
    if (has("twins")) {
      return [49, 125]
        .map((x) => oval(x, 27, 22, 22, HAIR, INK) + oval(x - 5, 18, 8, 4, "#ffffff26"))
        .join("");
    }
    if (has("pony")) {
      const band = has("headband")
        ? line("M50 56Q52 24 94 25Q122 26 131 47", 9, SHIRT) +
          line("M54 54Q57 29 94 29Q118 30 128 46", 2.5, ACCENT)
        : path("M46 45Q15 47 26 26Q34 23 46 35Q51 9 61 16Q72 26 46 45L32 70L27 63Z", "#fa694d");
      return (
        path("M50 36Q6 6 15 66Q19 94 7 94Q38 109 40 67L53 50Z", HAIR) + band
      );
    }
    if (has("flower")) {
      return (
        oval(54, 49, 9, 7, "#ff5e6c", INK, 2) +
        oval(44, 57, 8, 7, "#ff5e6c", INK, 2) +
        oval(53, 64, 8, 6, "#ff5e6c", INK, 2) +
        oval(61, 57, 8, 7, "#ff5e6c", INK, 2) +
        oval(53, 57, 4.5, 4.5, "#ffd452", INK, 1.8)
      );
    }
    if (has("star")) {
      return path(
        "M55 36L58 43L65 44L60 49L61 56L55 52L49 56L50 49L45 44L52 43Z",
        "#ffd859",
        INK,
        2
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
    glam:   "M43 96Q18 46 53 22Q84 2 123 21Q149 38 135 75Q122 52 104 40Q87 58 61 58Q62 88 45 107Z",
  };

  function head(idx, habit) {
    const { cut, details } = FACES[idx];
    const has = (s) => details.includes(s);
    const wear = headwear(details);
    const longHair = cut === "fringe" || cut === "bob" || cut === "glam";
    const tied = !wear && (cut === "bun" || cut === "knot");

    const behind =
      cut === "bald"
        ? ""
        : cut === "glam"
          ? path("M37 56Q42 15 90 14Q142 15 143 62Q156 95 142 118Q126 113 116 104Q89 102 64 105Q48 117 31 114Q21 91 37 56Z", HAIR) +
            line("M37 86Q33 98 41 106M139 84Q144 96 135 106", 2.5, "#ffffff33")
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
    const lashes = has("lashes");
    const eyes = [81, 115]
      .map(
        (x, i) =>
          oval(x, 73, 6.2, 5.2, PAPER) +
          oval(x + 1, 73, 3.8, 4.9, INK) +
          oval(x + 2, 71, 1.4, 1.4, "white") +
          (lashes
            ? line(
                i === 0
                  ? `M${x - 6} 70Q${x} 66 ${x + 6} 70M${x - 6} 70l-4 -3`
                  : `M${x - 6} 70Q${x} 66 ${x + 6} 70M${x + 6} 70l4 -3`,
                2.6
              )
            : "")
      )
      .join("");

    const frame = has("gold") ? "#ffcc51" : has("cat") ? "#ab2147" : INK;
    const glasses = has("shades")
      ? line("M56 67L65 69M95 69Q98 66 101 69M129 68L133 67", 3.8, "#f4b844") +
        path("M60 62Q89 61 96 69Q95 85 79 83Q64 82 60 62ZM100 69Q107 61 136 62Q132 82 117 83Q101 85 100 69Z", "#25212b", "#f4b844", 3) +
        line("M68 68l7 -3M108 68l7 -3", 2.5, "#ffffffb5")
      : has("glasses")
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
              lashes
                ? "M72 62Q80 56 88 60M107 60Q115 56 123 62"
                : expressive
                  ? "M72 63q8 -9 15 -4M108 63q7 -4 13 -1"
                  : "M73 62q7 -5 13 -1M108 61q7 -4 12 0",
              lashes ? 2.8 : idx % 2 ? 3 : 4.5
            )
          ) +
          group("blink", group("gaze", eyes)) +
          glasses +
          beard +
          line(idx % 2 ? "M98 79q5 4 8 -1" : "M99 71l6 8 -7 2", 2.4, "#783529") +
          group(
            "mouth",
            has("lips")
              ? path("M87 88Q94 83 99 87Q105 83 112 88Q105 99 94 96Z", "#d6294b", INK, 2.2) +
                line("M93 90Q99 92 106 89", 2.1, PAPER) +
                oval(104, 93, 2, 1, "#ffffffaa")
              : expressive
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
  const slimArm = (d) => line(d, 17) + line(d, 11.5, SKIN);
  const hand = (x, y) => oval(x, y, 8.5, 7, SKIN, INK);

  function customAvatar(idx, habit) {
    const neck = path("M82 94V109Q90 116 99 109V94", SKIN);

    if (habit === "party") {
      // Long sleek legs with hip-popped stance + strappy crimson stilettos
      const glamLegs =
        path("M72 162Q68 188 70 212H82Q85 190 89 166Z", SKIN) +
        path("M93 166Q100 190 107 212H118Q114 188 109 162Z", SKIN) +
        path("M67 209L83 209L86 221H65Z", SHIRT) +
        path("M106 209L119 209L132 221H105Z", SHIRT) +
        line("M68 214H83M107 214H125M70 205l10 4M108 205l10 4", 2, ACCENT);
      // Hourglass sweetheart off-shoulder ruby mini-dress with gold trim & subtle thigh slit
      const dress =
        path("M66 111Q90 105 114 111L112 126H68Z", SKIN) +
        path("M66 116Q78 123 90 116Q102 123 114 116Q115 129 106 141Q118 153 119 169Q104 173 98 164L95 172Q74 175 61 169Q63 153 74 141Q65 129 66 116Z", SHIRT) +
        path("M69 120Q77 142 93 171Q73 174 62 168Q64 153 74 141Z", SHADE, "none") +
        // Off-shoulder draped sleeves + gold sweetheart trim + waist accent + gold choker
        path("M59 117Q65 112 72 117L70 126Q62 125 58 122Z", SHIRT) +
        path("M108 117Q115 112 121 117L122 122Q118 125 110 126Z", SHIRT) +
        line("M68 118Q78 124 90 117Q102 124 112 118", 2.8, ACCENT) +
        line("M74 141Q90 146 106 141", 4, ACCENT) +
        neck +
        line("M83 107Q90 112 98 107", 3, ACCENT);
      // Left hand sassy on hip, right arm raising sparkling pink martini glass
      const hipArm = slimArm("M64 121Q45 135 67 144") + hand(69, 144);
      const glass = group(
        "toast-glass",
        slimArm("M116 121Q138 132 145 107") +
          path("M126 76H164L145 98Z", PAPER, INK, 2.4) +
          path("M131 82H159L145 97Z", "#ff668a", "none") +
          line("M145 98V115M136 115H154", 2.8) +
          oval(152, 81, 4.2, 4.2, "#d62839", INK, 1.8) +
          line("M148 72L155 83", 2, ACCENT) +
          hand(145, 108)
      );
      const sparkles = group(
        "sparkle",
        path("M164 62L166 68L172 70L166 72L164 78L162 72L156 70L162 68Z", "#ffd859", "none") +
          path("M28 84L30 89L35 91L30 93L28 98L26 93L21 91L26 89Z", "#ffd859", "none") +
          oval(174, 92, 3, 3, "#ff7aa2")
      );
      return glamLegs + group("breathe", dress + head(idx, habit) + hipArm + glass + sparkles);
    }

    if (habit === "bikini") {
      // Sun-kissed sculpted legs + beach sandals
      const beachLegs =
        path("M71 160Q65 186 67 212H80Q84 188 89 165Z", SKIN) +
        path("M93 165Q101 188 107 212H120Q117 186 110 160Z", SKIN) +
        path("M65 212H84Q88 218 82 220H63Z", ACCENT) +
        path("M105 212H126Q131 218 124 220H104Z", ACCENT) +
        line("M67 212Q74 205 81 212M108 212Q116 205 123 212", 2.5, SHIRT);
      // Hourglass sun-kissed torso + sculpted turquoise string bikini with gold ring
      const torso =
        path("M69 111Q90 105 111 111Q112 126 104 140Q117 151 113 163Q90 172 67 163Q63 151 76 140Q68 126 69 111Z", SKIN) +
        path("M71 115Q77 132 76 140Q66 151 69 162L67 162Q63 151 76 140Q68 126 70 115Z", SHADE, "none") +
        // Halter straps & sweetheart triangle cups + center gold ring
        line("M77 119L84 106M103 119L96 106", 2.8, SHIRT) +
        path("M69 130Q76 114 89 128Q90 129 91 128Q104 114 111 130Q101 135 90 131Q79 135 69 130Z", SHIRT) +
        oval(90, 129, 3, 3, "none", "#ffd25a", 2.4) +
        // Waist contour + belly button + tie-side bikini bottoms
        oval(90, 144, 1.5, 2.2, "#8f4e30") +
        path("M67 150Q90 156 113 150Q111 163 90 170Q69 163 67 150Z", SHIRT) +
        line("M66 151l-7 5m7 -5 -5 8M114 151l7 5m-7 -5 5 8", 2.2, SHIRT) +
        neck;
      const hipArm = slimArm("M69 116Q46 135 67 148") + hand(69, 148);
      const drink = group(
        "toast-glass",
        slimArm("M111 116Q136 136 144 118") +
          oval(148, 114, 14, 15, "#7b4c2d", INK, 2.6) +
          oval(148, 102, 11, 3.8, "#fff6dc", INK, 2) +
          line("M148 101L154 83L162 81", 2.8, ACCENT) +
          path("M133 88Q142 75 152 86Z", "#ff6b6b", INK, 2) +
          line("M142 83L145 101", 2, PAPER) +
          hand(141, 118)
      );
      const glint = group(
        "sparkle",
        path("M164 65L166 70L171 72L166 74L164 79L162 74L157 72L162 70Z", "#ffe066", "none")
      );
      return beachLegs + group("breathe", torso + head(idx, habit) + hipArm + drink + glint);
    }

    // Bombshell fitness coach (sculpted athletic hourglass + biker shorts + dumbbell curls)
    const gymLegs =
      // Toned bare calves + high-waisted charcoal biker shorts with coral side stripe + trainers
      path("M70 168Q66 190 68 208H80Q83 190 87 170Z", SKIN) +
      path("M93 170Q99 190 105 208H117Q115 190 110 168Z", SKIN) +
      path("M68 147Q90 144 112 147Q117 161 114 176L97 177L90 164L83 177L66 176Q63 161 68 147Z", "#2b3242") +
      line("M68 152L67 172M112 152L113 172", 3.5, SHIRT) +
      line("M68 150Q90 153 112 150", 2.4, ACCENT) +
      // Crisp ankle socks + sporty trainers
      path("M68 201H80V209H68Z", PAPER, INK, 2) +
      path("M105 201H117V209H105Z", PAPER, INK, 2) +
      path("M63 207H83Q90 212 86 219H60Z", PAPER) +
      path("M103 207H123Q133 212 129 219H102Z", PAPER) +
      line("M62 215H85M103 215H128", 3.5, SHIRT);
    const fitnessTorso =
      path("M69 111Q90 105 111 111Q112 125 104 139L112 148H68L76 139Q68 125 69 111Z", SKIN) +
      // Sculpted sweetheart athletic sports bra
      path("M74 108H81L84 122H72Z", SHIRT) +
      path("M99 108H106L108 122H96Z", SHIRT) +
      path("M69 119Q80 125 90 121Q100 125 111 119L109 132Q90 136 71 132Z", SHIRT) +
      line("M71 131Q90 135 109 131", 3, ACCENT) +
      // Subtle toned waist & abs contour
      line("M90 136v7M84 139q2 2 0 4M96 139q-2 2 0 4", 1.5, "#8c4a2e66") +
      neck;
    const dumbbell = (x, y) =>
      line(`M${x - 15} ${y}H${x + 15}`, 6, "#8c96a4") +
      path(`M${x - 20} ${y - 11}h9v22h-9Z`, "#303644", INK, 2.5) +
      path(`M${x + 11} ${y - 11}h9v22h-9Z`, "#303644", INK, 2.5) +
      line(`M${x - 15.5} ${y - 7}v14M${x + 15.5} ${y - 7}v14`, 2.4, ACCENT);
    const leftCurl = group(
      "curl-left",
      slimArm("M69 116Q49 138 47 118") + dumbbell(46, 114) + hand(46, 114)
    );
    const rightCurl = group(
      "curl-right",
      slimArm("M111 116Q136 134 144 106") + dumbbell(144, 102) + hand(144, 102)
    );
    const energy = group(
      "sparkle",
      line("M161 81l8 -5M164 91l9 -1M28 96l-7 -5", 3, ACCENT)
    );
    return gymLegs + group("breathe", fitnessTorso + head(idx, habit) + leftCurl + rightCurl + energy);
  }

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
    const { tone, locks, cloth, trim, customHabit } = FACES[idx];
    const habit = customHabit || HABITS[idx % HABITS.length];
    const mirror = !customHabit && (habit === "sip" || habit === "photo" || (idx >= 6 && habit === "write"));
    const jacket = habit === "type" || habit === "photo";
    const speed = status === "working" ? 0.64 : 1;

    let art;
    if (customHabit) {
      art = customAvatar(idx, habit);
    } else {
      const body =
        path("M55 153Q50 108 75 103H108Q128 106 123 155Q92 165 55 153Z", SHIRT) +
        path("M57 152L68 118Q66 152 121 151L120 156Q84 163 57 152", SHADE, "none") +
        (jacket
          ? path("M75 106L93 158H112L110 104", PAPER) + line("M70 111l5 12 -4 4 13 18", 2)
          : line("M78 108Q92 122 105 108", 4, ACCENT)) +
        path("M79 94V108Q89 118 103 107V94", SKIN);

      art = legs(habit) + group("breathe", body + head(idx, habit) + accessories(habit));
    }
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
