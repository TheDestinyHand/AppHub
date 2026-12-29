"""Seed ricco italiano e orientale: ~85 ingredienti canonici + 76 ricette reali e complete."""

# Ingredienti base caricabili con 1 tap ("Carica dispensa base")
BASIC_PANTRY_IDS = [
    "sale", "pepe", "olio", "aglio", "cipolla", "pasta", "riso", "uova",
    "pomodoro", "parmigiano", "limone", "origano", "peperoncino",
    "salsa_soia", "farina", "burro", "zucchero", "aceto",
]

# (id, nome_canonico, sinonimi, categoria, unit_default)
INGREDIENTS = [
    # Dispensa italiana & base
    ("pasta", "Pasta", ["spaghetti", "penne", "fusilli", "rigatoni", "bucatini", "tonnarelli"], "dispensa", "g"),
    ("riso", "Riso", ["riso basmati", "riso carnaroli", "riso arborio", "risotto"], "dispensa", "g"),
    ("riso_sushi", "Riso per sushi", ["riso giapponese", "riso chicco corto"], "dispensa", "g"),
    ("gnocchi", "Gnocchi di patate", ["gnocchi"], "frigo", "g"),
    ("lasagne", "Sfoglie per lasagne", ["lasagne"], "dispensa", "g"),
    ("uova", "Uova", ["uovo"], "frigo", "pz"),
    ("pomodoro", "Pomodoro / Passata", ["pomodori", "passata", "pelati", "pomodorini", "salsa di pomodoro"], "dispensa", "g"),
    ("olio", "Olio EVO", ["olio d'oliva", "olio extravergine", "olio"], "dispensa", "cucchiai"),
    ("aglio", "Aglio", ["spicchio d'aglio"], "freschi", "spicchi"),
    ("cipolla", "Cipolla", ["cipolle", "scalogno", "cipolla rossa"], "freschi", "pz"),
    ("parmigiano", "Parmigiano", ["grana", "parmigiano reggiano", "formaggio grattugiato"], "frigo", "g"),
    ("pecorino", "Pecorino romano", ["pecorino"], "frigo", "g"),
    ("mozzarella", "Mozzarella", ["fiordilatte", "mozzarella di bufala"], "frigo", "g"),
    ("ricotta", "Ricotta", ["ricotta vaccina"], "frigo", "g"),
    ("mascarpone", "Mascarpone", ["crema mascarpone"], "frigo", "g"),
    ("burro", "Burro", ["noce di burro"], "frigo", "g"),
    ("latte", "Latte", ["latte parzialmente scremato", "bevanda vegetale"], "frigo", "ml"),
    ("yogurt", "Yogurt greco", ["yogurt", "yogurt bianco"], "frigo", "g"),
    ("tonno", "Tonno in scatola", ["tonno", "tonno sott'olio", "tonno al naturale"], "dispensa", "scatolette"),
    ("pollo", "Petto / Coscia di pollo", ["pollo", "straccetti di pollo", "fettine di pollo"], "frigo", "g"),
    ("manzo", "Manzo (fettine / macinato)", ["carne di manzo", "macinato", "fettine di vitello", "spezzatino"], "frigo", "g"),
    ("maiale", "Maiale (lonza / macinato)", ["carne di maiale", "lonza"], "frigo", "g"),
    ("guanciale", "Guanciale / Pancetta", ["guanciale", "pancetta"], "frigo", "g"),
    ("prosciutto", "Prosciutto cotto / crudo", ["prosciutto", "prosciutto crudo", "fesa di tacchino"], "frigo", "g"),
    ("salmone", "Salmone", ["salmone affumicato", "filetto di salmone"], "frigo", "g"),
    ("pesce_bianco", "Filetto di pesce bianco", ["orata", "branzino", "merluzzo"], "frigo", "g"),
    ("gamberi", "Gamberi / Mazzancolle", ["gamberetti", "gamberi"], "frigo", "g"),
    ("tofu", "Tofu", ["tofu sodo", "tofu morbido"], "frigo", "g"),
    ("zucchina", "Zucchina", ["zucchine"], "freschi", "pz"),
    ("melanzana", "Melanzana", ["melanzane"], "freschi", "pz"),
    ("peperone", "Peperone", ["peperoni"], "freschi", "pz"),
    ("patata", "Patata", ["patate"], "freschi", "g"),
    ("carota", "Carota", ["carote"], "freschi", "pz"),
    ("sedano", "Sedano", ["costa di sedano"], "freschi", "gambi"),
    ("spinaci", "Spinaci", ["spinacino"], "freschi", "g"),
    ("broccoli", "Broccoli", ["broccolo", "cimette di broccolo"], "freschi", "g"),
    ("cetriolo", "Cetriolo", ["cetrioli"], "freschi", "pz"),
    ("cavolo", "Cavolo cappuccio / verza", ["cavolo", "verza"], "freschi", "g"),
    ("funghi", "Funghi", ["champignon", "shiitake", "funghi freschi"], "freschi", "g"),
    ("piselli", "Piselli", ["piselli surgelati", "piselli in scatola"], "dispensa", "g"),
    ("edamame", "Edamame", ["fagioli di soia"], "frigo", "g"),
    ("germogli", "Germogli di soia", ["germogli"], "freschi", "g"),
    ("ceci", "Ceci", ["ceci in scatola", "ceci lessi"], "dispensa", "g"),
    ("lenticchie", "Lenticchie", ["lenticchie in scatola"], "dispensa", "g"),
    ("fagioli", "Fagioli", ["fagioli cannellini", "fagioli borlotti"], "dispensa", "g"),
    ("pane", "Pane", ["pane in cassetta", "fette di pane", "panino", "pane raffermo"], "dispensa", "fette"),
    ("piadina", "Piadina", ["piadine", "wrap", "tortilla"], "dispensa", "pz"),
    ("farina", "Farina 00", ["farina", "farina di grano"], "dispensa", "g"),
    ("amido_mais", "Amido di mais (maizena)", ["maizena", "fecola"], "dispensa", "cucchiai"),
    ("pangrattato", "Pangrattato / Panko", ["pangrattato", "panko"], "dispensa", "g"),
    ("avena", "Fiocchi d'avena", ["avena"], "dispensa", "g"),
    ("savoiardi", "Savoiardi", ["biscotti savoiardi"], "dispensa", "g"),
    ("caffe", "Caffè espresso", ["caffè"], "dispensa", "ml"),
    ("cacao", "Cacao amaro", ["cacao in polvere"], "dispensa", "cucchiai"),
    ("zucchero", "Zucchero", ["zucchero di canna"], "dispensa", "cucchiai"),
    ("miele", "Miele", ["miele millefiori"], "dispensa", "cucchiai"),
    ("lievito_dolci", "Lievito per dolci", ["lievito"], "dispensa", "cucchiaini"),
    ("banana", "Banana", ["banane"], "freschi", "pz"),
    ("mela", "Mela", ["mele"], "freschi", "pz"),
    ("limone", "Limone", ["succo di limone", "limoni"], "freschi", "pz"),
    ("lime", "Lime", ["succo di lime"], "freschi", "pz"),
    ("burro_arachidi", "Burro d'arachidi", ["crema di arachidi"], "dispensa", "cucchiai"),
    ("arachidi", "Arachidi tostate", ["noccioline"], "dispensa", "g"),
    ("mandorle", "Mandorle", ["mandorle pelate"], "dispensa", "g"),
    ("pesto", "Pesto alla genovese", ["pesto", "pesto di basilico"], "frigo", "g"),
    ("brodo", "Brodo (vegetale / carne / dashi)", ["brodo", "dado", "dashi"], "dispensa", "ml"),
    ("vino_bianco", "Vino bianco da cucina", ["vino bianco", "vino"], "dispensa", "ml"),
    ("aceto", "Aceto di vino / mele", ["aceto"], "dispensa", "cucchiai"),
    ("sale", "Sale", ["sale fino", "sale grosso"], "spezie", "qb"),
    ("pepe", "Pepe nero", ["pepe"], "spezie", "qb"),
    ("peperoncino", "Peperoncino", ["peperoncino secco", "fiocchi di peperoncino"], "spezie", "qb"),
    ("origano", "Origano / Salvia / Rosmarino", ["origano", "salvia", "rosmarino", "erbe aromatiche"], "spezie", "qb"),
    ("basilico", "Basilico fresco", ["basilico", "basilico thai"], "freschi", "foglie"),
    ("zafferano", "Zafferano", ["bustina di zafferano"], "spezie", "bustine"),
    # Dispensa orientale dedicata
    ("salsa_soia", "Salsa di soia", ["soia", "shoyu", "tamari"], "dispensa", "cucchiai"),
    ("zenzero", "Zenzero fresco", ["zenzero", "radice di zenzero"], "freschi", "cm"),
    ("cipollotto", "Cipollotto fresco", ["cipollotti", "erba cipollina"], "freschi", "pz"),
    ("olio_sesamo", "Olio di sesamo", ["olio di sesamo tostato"], "dispensa", "cucchiaini"),
    ("sesamo", "Semi di sesamo", ["sesamo"], "spezie", "cucchiaini"),
    ("aceto_riso", "Aceto di riso / Mirin", ["aceto di riso", "mirin"], "dispensa", "cucchiai"),
    ("miso", "Pasta di miso", ["miso", "miso bianco", "miso rosso"], "frigo", "cucchiai"),
    ("latte_cocco", "Latte di cocco", ["latte di cocco in lattina"], "dispensa", "ml"),
    ("pasta_curry", "Pasta / Cubetti di curry", ["curry", "curry giallo", "curry verde", "curry rosso"], "dispensa", "cucchiai"),
    ("ramen", "Noodles ramen", ["ramen", "spaghetti ramen"], "dispensa", "g"),
    ("udon", "Noodles udon", ["udon"], "dispensa", "g"),
    ("noodles_riso", "Spaghetti / Noodles di riso", ["noodles di riso", "vermicelli di riso", "noodles"], "dispensa", "g"),
    ("carta_riso", "Fogli di carta di riso", ["carta di riso"], "dispensa", "pz"),
    ("alga_nori", "Alga nori", ["nori", "fogli di nori"], "dispensa", "fogli"),
    ("kimchi", "Kimchi", ["cavolo kimchi"], "frigo", "g"),
    ("gochujang", "Gochujang (pasta piccante coreana)", ["gochujang"], "frigo", "cucchiai"),
    ("tteok", "Tteok (gnocchi di riso coreani)", ["tteok", "gnocchi di riso"], "dispensa", "g"),
    ("salsa_pesce", "Salsa di pesce / ostriche", ["salsa di pesce", "fish sauce", "salsa di ostriche"], "dispensa", "cucchiai"),
    ("coriandolo", "Coriandolo / Menta", ["coriandolo", "menta"], "freschi", "foglie"),
]

# Tuple: (id, title, cuisine, prep_min, servings, meal_type, tags, kcal, steps_it, ingredients)
# ingredients: [(ing_id, qty, unit, optional)]
RECIPES = [
    # =========================================================================
    # CUCINA ITALIANA (39 ricette)
    # =========================================================================
    ("pasta_carbonara", "Spaghetti alla Carbonara", "italiana", 20, 2, "pranzo", ["classica", "proteica"], 640,
     "1. Cuoci la pasta in acqua salata.\n2. Rosola il guanciale a listarelle in padella senza olio finché è croccante.\n3. Mescola tuorli/uova, pecorino e pepe nero con un cucchiaio di grasso del guanciale.\n4. Scola la pasta nella padella spenta, aggiungi la crema d'uovo e manteca con poca acqua di cottura.",
     [("pasta", 180, "g", 0), ("guanciale", 90, "g", 0), ("uova", 3, "pz", 0), ("pecorino", 60, "g", 0), ("pepe", 1, "qb", 0)]),

    ("pasta_amatriciana", "Bucatini all'Amatriciana", "italiana", 25, 2, "pranzo", ["classica", "comfort"], 610,
     "1. Rosola il guanciale a fuoco medio con un pizzico di peperoncino.\n2. Sfuma con poco vino bianco, poi aggiungi la passata di pomodoro e cuoci 12 minuti.\n3. Scola la pasta al dente nel sugo e manteca fuori dal fuoco con pecorino grattugiato.",
     [("pasta", 180, "g", 0), ("guanciale", 90, "g", 0), ("pomodoro", 300, "g", 0), ("pecorino", 50, "g", 0), ("peperoncino", 1, "qb", 1), ("vino_bianco", 30, "ml", 1)]),

    ("pasta_cacio_pepe", "Tonnarelli Cacio e Pepe", "italiana", 15, 2, "pranzo", ["veloce", "classica"], 580,
     "1. Tosta il pepe nero macinato in padella e aggiungi un mestolo d'acqua di cottura.\n2. Prepara una crema densa mescolando pecorino e acqua di cottura tiepida.\n3. Scola la pasta al dente in padella, spegni il fuoco e manteca con la crema di pecorino.",
     [("pasta", 180, "g", 0), ("pecorino", 80, "g", 0), ("pepe", 2, "qb", 0)]),

    ("pasta_aglio_olio", "Spaghetti aglio, olio e peperoncino", "italiana", 15, 1, "pranzo", ["veloce", "economica"], 480,
     "1. Cuoci la pasta in acqua salata.\n2. Scalda olio EVO a fuoco dolce con aglio a lamelle e peperoncino senza bruciare l'aglio.\n3. Salta la pasta al dente in padella con un mestolo d'acqua di cottura fino a formare una cremina.",
     [("pasta", 90, "g", 0), ("olio", 2, "cucchiai", 0), ("aglio", 2, "spicchi", 0), ("peperoncino", 1, "qb", 1)]),

    ("pasta_pomodoro", "Pasta al pomodoro e basilico", "italiana", 15, 1, "pranzo", ["veloce", "classica"], 490,
     "1. Scalda olio EVO e aglio, poi versa il pomodoro e cuoci 10 minuti aggiustando di sale.\n2. Profuma con basilico fresco a fuoco spento.\n3. Manteca la pasta al dente e completa con parmigiano.",
     [("pasta", 90, "g", 0), ("pomodoro", 160, "g", 0), ("olio", 1, "cucchiai", 0), ("aglio", 1, "spicchi", 0), ("basilico", 5, "foglie", 1), ("parmigiano", 20, "g", 1)]),

    ("pasta_pesto", "Pasta al pesto alla genovese", "italiana", 12, 1, "pranzo", ["veloce"], 540,
     "1. Cuoci la pasta in acqua salata.\n2. Stempera il pesto in una ciotola con due cucchiai di acqua di cottura.\n3. Condisci la pasta fuori dal fuoco e spolvera di parmigiano.",
     [("pasta", 90, "g", 0), ("pesto", 45, "g", 0), ("parmigiano", 15, "g", 1)]),

    ("pasta_ragu", "Pasta al ragù veloce di manzo", "italiana", 35, 2, "pranzo", ["comfort", "proteica"], 620,
     "1. Tritare cipolla, carota e sedano e soffriggerli in olio EVO per 5 minuti.\n2. Aggiungi il manzo macinato, rosola bene e sfuma con vino bianco.\n3. Versa il pomodoro, sala e lascia sobbollire 20 minuti; condisci la pasta con parmigiano.",
     [("pasta", 180, "g", 0), ("manzo", 200, "g", 0), ("pomodoro", 300, "g", 0), ("cipolla", 1, "pz", 0), ("carota", 1, "pz", 0), ("olio", 2, "cucchiai", 0), ("sedano", 1, "gambi", 1), ("vino_bianco", 40, "ml", 1), ("parmigiano", 30, "g", 1)]),

    ("risotto_milanese", "Risotto alla milanese (zafferano)", "italiana", 25, 2, "pranzo", ["classica", "cremosa"], 540,
     "1. Appassisci la cipolla tritata fine nel burro, poi tosta il riso per 2 minuti.\n2. Sfuma con vino bianco e porta a cottura aggiungendo brodo caldo un mestolo alla volta.\n3. A 5 minuti dalla fine unisci lo zafferano sciolto nel brodo.\n4. Manteca fuori dal fuoco con burro freddo e parmigiano.",
     [("riso", 160, "g", 0), ("brodo", 600, "ml", 0), ("zafferano", 1, "bustine", 0), ("burro", 30, "g", 0), ("parmigiano", 40, "g", 0), ("cipolla", 1, "pz", 0), ("vino_bianco", 40, "ml", 1)]),

    ("pasta_tonno", "Pasta al tonno e pomodoro", "italiana", 15, 1, "pranzo", ["veloce", "proteica"], 560,
     "1. Soffriggi aglio in olio EVO, aggiungi pomodoro e cuoci 8 minuti.\n2. Unisci il tonno scolato negli ultimi 2 minuti.\n3. Salta la pasta al dente con origano o pepe nero.",
     [("pasta", 90, "g", 0), ("tonno", 1, "scatolette", 0), ("pomodoro", 130, "g", 0), ("olio", 1, "cucchiai", 0), ("aglio", 1, "spicchi", 1), ("origano", 1, "qb", 1)]),

    ("pasta_fagioli", "Pasta e fagioli rustica", "italiana", 25, 2, "cena", ["comfort", "economica"], 530,
     "1. Soffriggi cipolla, aglio e carota tritati in olio EVO.\n2. Aggiungi i fagioli con un po' di pomodoro e brodo; frullane metà per rendere il brodo cremoso.\n3. Cuoci la pasta corta direttamente nella pentola e servi con olio a crudo e pepe.",
     [("pasta", 140, "g", 0), ("fagioli", 250, "g", 0), ("pomodoro", 120, "g", 0), ("cipolla", 1, "pz", 0), ("olio", 2, "cucchiai", 0), ("brodo", 400, "ml", 1), ("carota", 1, "pz", 1)]),

    ("pasta_ceci", "Pasta e ceci cremosa", "italiana", 20, 1, "cena", ["comfort", "proteica"], 550,
     "1. Soffriggi aglio e rosmarino/origano in olio EVO.\n2. Unisci ceci e poca acqua, schiacciane metà con la forchetta.\n3. Cuoci la pasta e manteca nella crema di ceci con pepe nero.",
     [("pasta", 75, "g", 0), ("ceci", 160, "g", 0), ("olio", 1, "cucchiai", 0), ("aglio", 1, "spicchi", 0), ("origano", 1, "qb", 1)]),

    ("minestrone_classico", "Minestrone di verdure e fagioli", "italiana", 35, 2, "cena", ["leggera", "comfort"], 360,
     "1. Taglia a dadini patata, carota, zucchina, cipolla e sedano.\n2. Rosola tutto in pentola con olio EVO per 5 minuti, copri con brodo e cuoci 25 minuti.\n3. Aggiungi fagioli e spinaci negli ultimi 5 minuti e servi con parmigiano.",
     [("patata", 180, "g", 0), ("carota", 2, "pz", 0), ("zucchina", 1, "pz", 0), ("cipolla", 1, "pz", 0), ("fagioli", 150, "g", 0), ("brodo", 700, "ml", 0), ("olio", 2, "cucchiai", 0), ("spinaci", 60, "g", 1), ("parmigiano", 20, "g", 1)]),

    ("lasagna_rapida", "Lasagna rapida in padella", "italiana", 25, 2, "cena", ["comfort"], 630,
     "1. Rosola il manzo macinato con cipolla e pomodoro per 10 minuti.\n2. Spezza le sfoglie di lasagna e immergile nel sugo allungato con poco brodo; copri per 10 minuti.\n3. Completa con mozzarella a dadini e parmigiano finché fonde.",
     [("lasagne", 150, "g", 0), ("manzo", 180, "g", 0), ("pomodoro", 300, "g", 0), ("mozzarella", 100, "g", 0), ("parmigiano", 30, "g", 0), ("cipolla", 1, "pz", 1)]),

    ("gnocchi_sorrentina", "Gnocchi alla sorrentina", "italiana", 20, 2, "pranzo", ["comfort", "veloce"], 580,
     "1. Cuoci la passata di pomodoro con olio, aglio e basilico per 10 minuti.\n2. Lessa gli gnocchi (salgono a galla in 2 minuti) e trasferiscili nel sugo.\n3. Aggiungi mozzarella a cubetti e parmigiano e lascia filare 2 minuti coperto.",
     [("gnocchi", 350, "g", 0), ("pomodoro", 250, "g", 0), ("mozzarella", 120, "g", 0), ("parmigiano", 30, "g", 0), ("olio", 1, "cucchiai", 0), ("basilico", 6, "foglie", 1)]),

    ("pasta_zucchine_limone", "Pasta zucchine, limone e parmigiano", "italiana", 18, 1, "pranzo", ["fresca", "veloce"], 500,
     "1. Taglia la zucchina a rondelle sottili e rosolala in padella con olio e aglio.\n2. Scola la pasta al dente nella padella, aggiungi scorza e poco succo di limone.\n3. Manteca con parmigiano e pepe nero.",
     [("pasta", 90, "g", 0), ("zucchina", 1, "pz", 0), ("limone", 1, "pz", 0), ("parmigiano", 25, "g", 0), ("olio", 1, "cucchiai", 0)]),

    ("pasta_ricotta", "Pasta con ricotta e pepe nero", "italiana", 12, 1, "pranzo", ["veloce", "cremosa"], 520,
     "1. Cuoci la pasta al dente.\n2. Stempera la ricotta in ciotola con acqua di cottura calda e pepe nero.\n3. Manteca la pasta nella crema e spolvera con parmigiano.",
     [("pasta", 90, "g", 0), ("ricotta", 100, "g", 0), ("pepe", 1, "qb", 0), ("parmigiano", 15, "g", 1)]),

    ("riso_pollo", "Riso basmati con pollo al limone", "italiana", 20, 1, "pranzo", ["proteica", "palestra"], 590,
     "1. Cuoci il riso per assorbimento.\n2. Rosola straccetti di pollo infarinati leggermente in olio EVO.\n3. Sfuma con succo di limone e servi sopra il riso.",
     [("riso", 90, "g", 0), ("pollo", 180, "g", 0), ("olio", 1, "cucchiai", 0), ("limone", 1, "pz", 0), ("farina", 10, "g", 1)]),

    ("riso_tonno_zucchine", "Riso saltato con zucchine e tonno", "italiana", 20, 1, "pranzo", ["bilanciata", "veloce"], 540,
     "1. Cuoci il riso e scolalo al dente.\n2. Salta le zucchine a dadini in padella con olio e aglio.\n3. Unisci tonno scolato e riso e salta 2 minuti a fuoco vivo.",
     [("riso", 85, "g", 0), ("tonno", 1, "scatolette", 0), ("zucchina", 1, "pz", 0), ("olio", 1, "cucchiai", 0)]),

    ("polpette_sugo", "Polpette al sugo della nonna", "italiana", 35, 2, "cena", ["comfort", "proteica"], 570,
     "1. Impasta manzo macinato, uovo, parmigiano, pangrattato, sale e pepe; forma le polpette.\n2. Rosolale brevemente in padella con olio EVO.\n3. Aggiungi la passata di pomodoro e cuoci coperto per 20 minuti.",
     [("manzo", 250, "g", 0), ("uova", 1, "pz", 0), ("parmigiano", 30, "g", 0), ("pangrattato", 35, "g", 0), ("pomodoro", 300, "g", 0), ("olio", 2, "cucchiai", 0)]),

    ("scaloppine_limone", "Scaloppine di pollo al limone", "italiana", 15, 2, "cena", ["veloce", "proteica"], 420,
     "1. Infarina leggermente le fettine di pollo.\n2. Rosolale 2 minuti per lato in padella con burro e olio.\n3. Sfuma con succo di limone e poca acqua calda fino a creare una salsina cremosa.",
     [("pollo", 260, "g", 0), ("limone", 1, "pz", 0), ("farina", 20, "g", 0), ("burro", 20, "g", 0), ("olio", 1, "cucchiai", 0)]),

    ("pollo_cacciatora", "Pollo alla cacciatora veloce", "italiana", 35, 2, "cena", ["classica", "proteica"], 510,
     "1. Rosola i pezzi di pollo con olio, cipolla, carota e aglio.\n2. Sfuma con vino bianco e lascia evaporare.\n3. Aggiungi pomodoro e origano/rosmarino e cuoci coperto 22 minuti.",
     [("pollo", 320, "g", 0), ("pomodoro", 250, "g", 0), ("cipolla", 1, "pz", 0), ("carota", 1, "pz", 0), ("olio", 2, "cucchiai", 0), ("vino_bianco", 50, "ml", 1), ("origano", 1, "qb", 1)]),

    ("saltimbocca_romana", "Saltimbocca alla romana", "italiana", 15, 2, "cena", ["veloce", "classica"], 450,
     "1. Appoggia una fetta di prosciutto e una foglia di salvia/erbe su ogni fettina di manzo/pollo.\n2. Infarina il lato inferiore e rosola nel burro per 2 minuti.\n3. Sfuma con vino bianco e servi subito col fondo di cottura.",
     [("manzo", 240, "g", 0), ("prosciutto", 70, "g", 0), ("burro", 25, "g", 0), ("vino_bianco", 50, "ml", 0), ("origano", 1, "qb", 1)]),

    ("spezzatino_patate", "Spezzatino di manzo con patate", "italiana", 45, 2, "cena", ["comfort", "proteica"], 590,
     "1. Infarina i bocconcini di manzo e rosolali in pentola con olio, cipolla e carota.\n2. Sfuma con vino bianco, aggiungi pomodoro e brodo e cuoci coperto 25 minuti.\n3. Unisci le patate a cubetti e prosegui altri 15 minuti fino a tenerezza.",
     [("manzo", 300, "g", 0), ("patata", 300, "g", 0), ("carota", 1, "pz", 0), ("cipolla", 1, "pz", 0), ("pomodoro", 180, "g", 0), ("brodo", 300, "ml", 0), ("farina", 15, "g", 1)]),

    ("parmigiana_padella", "Parmigiana di melanzane in padella", "italiana", 30, 2, "cena", ["vegetariana", "comfort"], 520,
     "1. Taglia le melanzane a fette sottili e grigliale o rosolale in padella con poco olio.\n2. Alterna nella stessa padella strati di melanzane, pomodoro, mozzarella, parmigiano e basilico.\n3. Copri e cuoci a fuoco dolce 10 minuti finché fila.",
     [("melanzana", 2, "pz", 0), ("pomodoro", 280, "g", 0), ("mozzarella", 130, "g", 0), ("parmigiano", 40, "g", 0), ("olio", 2, "cucchiai", 0), ("basilico", 6, "foglie", 1)]),

    ("pesce_forno_patate", "Pesce al forno con patate e limone", "italiana", 30, 2, "cena", ["leggera", "proteica"], 460,
     "1. Affetta le patate molto sottili e condiscile in teglia con olio, sale e origano; inforna 15 min a 200°C.\n2. Adagia i filetti di pesce bianco sopra le patate con fettine di limone e pomodorini.\n3. Cuoci altri 12–15 minuti finché il pesce è morbido.",
     [("pesce_bianco", 300, "g", 0), ("patata", 280, "g", 0), ("limone", 1, "pz", 0), ("olio", 2, "cucchiai", 0), ("origano", 1, "qb", 1), ("pomodoro", 100, "g", 1)]),

    ("frittata_zucchine", "Frittata di zucchine in padella", "italiana", 15, 1, "cena", ["proteica", "veloce"], 390,
     "1. Taglia la zucchina a rondelle e saltala 5 minuti con olio e cipolla.\n2. Sbatti le uova con parmigiano, sale e pepe e versale in padella.\n3. Cuoci 4 minuti coperto, gira la frittata e dorala 2 minuti.",
     [("uova", 3, "pz", 0), ("zucchina", 1, "pz", 0), ("olio", 1, "cucchiai", 0), ("parmigiano", 15, "g", 1)]),

    ("frittata_spinaci", "Frittata con spinaci e ricotta", "italiana", 15, 1, "cena", ["proteica", "low-carb"], 410,
     "1. Appassisci gli spinaci in padella con un filo d'olio.\n2. Versa le uova sbattute e distribuisci fiocchi di ricotta sopra.\n3. Cuoci coperto a fuoco medio 6 minuti.",
     [("uova", 3, "pz", 0), ("spinaci", 100, "g", 0), ("ricotta", 60, "g", 1), ("olio", 1, "cucchiai", 0)]),

    ("uova_al_pomodoro", "Uova in purgatorio (al pomodoro)", "italiana", 15, 1, "cena", ["comfort", "veloce"], 430,
     "1. Cuoci il pomodoro con olio, aglio e origano per 8 minuti.\n2. Crea due incavi nel sugo e rompi dentro le uova.\n3. Copri 4 minuti finché l'albume si rapprende e servi con pane tostato.",
     [("uova", 2, "pz", 0), ("pomodoro", 180, "g", 0), ("pane", 2, "fette", 0), ("olio", 1, "cucchiai", 0), ("origano", 1, "qb", 1)]),

    ("pollo_patate", "Pollo in padella con patate a cubetti", "italiana", 25, 1, "cena", ["proteica", "bilanciata"], 570,
     "1. Taglia le patate a cubetti piccoli e cuocile coperte in padella con olio per 12 minuti.\n2. Aggiungi il pollo a bocconcini, sale e origano.\n3. Rosola scoperto altri 10 minuti finché tutto è dorato.",
     [("pollo", 180, "g", 0), ("patata", 200, "g", 0), ("olio", 1, "cucchiai", 0), ("origano", 1, "qb", 1)]),

    ("pollo_spinaci", "Straccetti di pollo con spinaci e limone", "italiana", 15, 1, "cena", ["proteica", "leggera"], 380,
     "1. Rosola gli straccetti di pollo a fuoco vivo in olio EVO.\n2. Unisci gli spinaci freschi per 2 minuti finché appassiscono.\n3. Sfuma con succo di limone e pepe nero.",
     [("pollo", 180, "g", 0), ("spinaci", 120, "g", 0), ("olio", 1, "cucchiai", 0), ("limone", 1, "pz", 1)]),

    ("caprese_classica", "Caprese pomodoro, mozzarella e basilico", "italiana", 5, 1, "pranzo", ["zero-fuochi", "fresca"], 390,
     "1. Affetta mozzarella e pomodori maturi alternandoli sul piatto.\n2. Condisci con olio EVO, sale, origano e foglie di basilico fresco.\n3. Servi con pane croccante.",
     [("mozzarella", 125, "g", 0), ("pomodoro", 180, "g", 0), ("olio", 1, "cucchiai", 0), ("basilico", 5, "foglie", 1), ("pane", 2, "fette", 1)]),

    ("piadina_prosciutto_mozz", "Piadina prosciutto e mozzarella", "italiana", 8, 1, "cena", ["veloce"], 520,
     "1. Scalda la piadina 1 minuto per lato in padella calda.\n2. Farcisci metà piadina con prosciutto e mozzarella a fette.\n3. Richiudi e scalda 2 minuti finché la mozzarella fila.",
     [("piadina", 1, "pz", 0), ("prosciutto", 70, "g", 0), ("mozzarella", 80, "g", 0)]),

    ("bruschette_pomodoro", "Bruschette al pomodoro e aglio", "italiana", 10, 2, "snack", ["veloce", "vegetariana"], 340,
     "1. Taglia il pomodoro a dadini e condiscilo con olio, sale, basilico e origano.\n2. Tosta bene le fette di pane e strofinale leggermente con uno spicchio d'aglio.\n3. Distribuisci il pomodoro sopra e servi subito.",
     [("pane", 4, "fette", 0), ("pomodoro", 200, "g", 0), ("olio", 2, "cucchiai", 0), ("aglio", 1, "spicchi", 0), ("basilico", 5, "foglie", 1)]),

    ("panzanella_toscana", "Panzanella toscana estiva", "italiana", 15, 2, "pranzo", ["zero-fuochi", "fresca"], 410,
     "1. Bagna brevemente il pane raffermo in acqua e aceto, poi strizzalo e sbriciolalo.\n2. Unisci pomodori, cetriolo a rondelle, cipolla fine e basilico.\n3. Condisci con olio EVO, sale e pepe e lascia riposare 10 minuti.",
     [("pane", 4, "fette", 0), ("pomodoro", 220, "g", 0), ("cetriolo", 1, "pz", 0), ("cipolla", 1, "pz", 0), ("olio", 2, "cucchiai", 0), ("aceto", 1, "cucchiai", 0), ("basilico", 6, "foglie", 1)]),

    ("insalata_ceci_tonno", "Insalata fredda di ceci e tonno", "italiana", 5, 1, "pranzo", ["zero-fuochi", "proteica"], 460,
     "1. Sciacqua i ceci sotto acqua fredda.\n2. Mescola con tonno scolato, cipolla fine, olio EVO e succo di limone.\n3. Regola di sale e pepe nero.",
     [("ceci", 180, "g", 0), ("tonno", 1, "scatolette", 0), ("olio", 1, "cucchiai", 0), ("limone", 1, "pz", 1)]),

    ("zuppa_lenticchie", "Lenticchie veloci al pomodoro", "italiana", 20, 1, "cena", ["comfort", "economica"], 440,
     "1. Soffriggi cipolla e carota a dadini in olio EVO.\n2. Unisci lenticchie e pomodoro e cuoci 15 minuti.\n3. Servi caldo con pane tostato.",
     [("lenticchie", 200, "g", 0), ("pomodoro", 120, "g", 0), ("cipolla", 1, "pz", 0), ("olio", 1, "cucchiai", 0), ("carota", 1, "pz", 1)]),

    ("tiramisu_classico", "Tiramisù classico in ciotola", "italiana", 20, 4, "snack", ["dolce", "classica"], 450,
     "1. Monta i tuorli con lo zucchero e incorpora il mascarpone; unisci delicatamente gli albumi montati.\n2. Inzuppa velocemente i savoiardi nel caffè freddo.\n3. Alterna strati di savoiardi e crema, spolvera con cacao amaro e raffredda in frigo.",
     [("mascarpone", 250, "g", 0), ("uova", 3, "pz", 0), ("savoiardi", 200, "g", 0), ("caffe", 150, "ml", 0), ("zucchero", 4, "cucchiai", 0), ("cacao", 2, "cucchiai", 0)]),

    ("torta_mele", "Torta di mele morbida", "italiana", 45, 6, "colazione", ["dolce", "classica"], 320,
     "1. Monta uova e zucchero, poi aggiungi burro fuso, latte, farina e lievito.\n2. Sbuccia e affetta le mele; incorporane metà nell'impasto e disponi le altre sopra.\n3. Cuoci in forno a 180°C per 35 minuti.",
     [("mela", 3, "pz", 0), ("farina", 200, "g", 0), ("uova", 2, "pz", 0), ("zucchero", 6, "cucchiai", 0), ("burro", 60, "g", 0), ("latte", 100, "ml", 0), ("lievito_dolci", 2, "cucchiaini", 0)]),

    ("porridge_avena", "Porridge d'avena, banana e arachidi", "italiana", 8, 1, "colazione", ["energia", "palestra"], 470,
     "1. Cuoci fiocchi d'avena e latte a fuoco dolce per 5 minuti mescolando.\n2. Trasferisci in ciotola e completa con banana a rondelle e burro d'arachidi.",
     [("avena", 60, "g", 0), ("latte", 200, "ml", 0), ("banana", 1, "pz", 0), ("burro_arachidi", 1, "cucchiai", 1)]),

    # =========================================================================
    # CUCINA GIAPPONESE (12 ricette)
    # =========================================================================
    ("ramen_veloce", "Ramen veloce al miso e uovo morbido", "giapponese", 20, 1, "cena", ["comfort", "veloce"], 560,
     "1. Lessa un uovo per 6 minuti e mezzo, poi raffreddalo in acqua fredda e sguscialo.\n2. Scalda brodo con aglio, zenzero grattugiato, salsa di soia e pasta di miso (senza far bollire il miso).\n3. Cuoci i noodles ramen, mettili in ciotola col brodo e completa con uovo a metà, cipollotto e alga nori.",
     [("ramen", 100, "g", 0), ("brodo", 450, "ml", 0), ("miso", 1, "cucchiai", 0), ("salsa_soia", 1, "cucchiai", 0), ("uova", 1, "pz", 0), ("zenzero", 1, "cm", 1), ("cipollotto", 1, "pz", 1), ("alga_nori", 1, "fogli", 1)]),

    ("yaki_udon", "Yaki Udon (udon saltati in padella)", "giapponese", 18, 2, "pranzo", ["veloce", "comfort"], 540,
     "1. Sbollenta gli udon 2 minuti e scolali.\n2. Salta in padella cavolo, carota a julienne e pollo/maiale con olio di sesamo e aglio.\n3. Aggiungi gli udon e condisci con salsa di soia e aceto di riso/mirin; servi con cipollotto e sesamo.",
     [("udon", 300, "g", 0), ("cavolo", 120, "g", 0), ("carota", 1, "pz", 0), ("salsa_soia", 3, "cucchiai", 0), ("olio_sesamo", 1, "cucchiaini", 0), ("pollo", 150, "g", 1), ("cipollotto", 1, "pz", 1), ("sesamo", 1, "cucchiaini", 1)]),

    ("pollo_teriyaki", "Pollo Teriyaki con riso", "giapponese", 20, 2, "cena", ["proteica", "classica"], 590,
     "1. Cuoci il riso al vapore o per assorbimento.\n2. Rosola il pollo a bocconcini in padella fino a doratura.\n3. Versa la glassa (salsa di soia, aceto di riso/mirin, miele o zucchero, zenzero) e fai restringere 3 minuti.\n4. Servi sul riso con semi di sesamo e cipollotto.",
     [("pollo", 300, "g", 0), ("riso", 160, "g", 0), ("salsa_soia", 3, "cucchiai", 0), ("aceto_riso", 2, "cucchiai", 0), ("miele", 1, "cucchiai", 0), ("zenzero", 1, "cm", 1), ("sesamo", 1, "cucchiaini", 1), ("cipollotto", 1, "pz", 1)]),

    ("oyakodon", "Oyakodon (ciotola di riso, pollo e uovo)", "giapponese", 20, 2, "pranzo", ["comfort", "proteica"], 580,
     "1. Cuoci il riso.\n2. In padella fai sobbollire cipolla a fettine con brodo, salsa di soia, aceto di riso/mirin e un pizzico di zucchero.\n3. Aggiungi il pollo a bocconcini per 5 minuti, poi versa sopra le uova leggermente sbattute e copri 2 minuti finché restano morbide.\n4. Fai scivolare tutto sopra il riso.",
     [("riso", 160, "g", 0), ("pollo", 240, "g", 0), ("uova", 3, "pz", 0), ("cipolla", 1, "pz", 0), ("brodo", 180, "ml", 0), ("salsa_soia", 2, "cucchiai", 0), ("aceto_riso", 1, "cucchiai", 1), ("cipollotto", 1, "pz", 1)]),

    ("gyudon", "Gyudon (riso con manzo e cipolla)", "giapponese", 20, 2, "cena", ["veloce", "proteica"], 610,
     "1. Affetta finemente cipolla e manzo.\n2. Cuoci la cipolla in brodo, salsa di soia, aceto di riso/mirin, zucchero e zenzero per 5 minuti.\n3. Unisci il manzo per 4 minuti finché è tenero e servi sopra riso caldo con cipollotto.",
     [("riso", 160, "g", 0), ("manzo", 250, "g", 0), ("cipolla", 1, "pz", 0), ("brodo", 150, "ml", 0), ("salsa_soia", 3, "cucchiai", 0), ("aceto_riso", 2, "cucchiai", 0), ("zenzero", 1, "cm", 1), ("cipollotto", 1, "pz", 1)]),

    ("tamagoyaki", "Tamagoyaki (frittata arrotolata giapponese)", "giapponese", 12, 1, "colazione", ["veloce", "proteica"], 310,
     "1. Sbatti le uova con un cucchiaino di salsa di soia, un pizzico di zucchero e poco brodo.\n2. Versa uno strato sottile in padella unta, arrotola da un lato quando si rapprende.\n3. Ripeti 3 volte versando nuovo uovo sotto il rotolo, poi affetta a rondelle.",
     [("uova", 3, "pz", 0), ("salsa_soia", 1, "cucchiai", 0), ("zucchero", 1, "cucchiai", 0), ("olio", 1, "cucchiai", 0)]),

    ("curry_giapponese", "Curry giapponese (Katsu / Pollo Curry)", "giapponese", 35, 2, "cena", ["comfort"], 630,
     "1. Rosola cipolla, carota e patata a cubetti con bocconcini di pollo.\n2. Copri con brodo e lascia sobbollire 15 minuti finché le verdure sono morbide.\n3. Sciogli la pasta/cubetti di curry nella pentola e cuoci altri 5 minuti fino a densità cremosa; servi con riso.",
     [("riso", 160, "g", 0), ("pollo", 250, "g", 0), ("patata", 200, "g", 0), ("carota", 1, "pz", 0), ("cipolla", 1, "pz", 0), ("pasta_curry", 2, "cucchiai", 0), ("brodo", 400, "ml", 0)]),

    ("onigiri_tonno", "Onigiri ripieni al tonno", "giapponese", 15, 2, "snack", ["veloce", "portatile"], 390,
     "1. Cuoci il riso per sushi e lascialo intiepidire.\n2. Mescola tonno scolato con un filo di salsa di soia (e yogurt/maionese).\n3. Con mani bagnate e salate forma triangoli di riso con il ripieno al centro e avvolgi con una striscia di alga nori.",
     [("riso_sushi", 160, "g", 0), ("tonno", 1, "scatolette", 0), ("alga_nori", 2, "fogli", 0), ("salsa_soia", 1, "cucchiai", 1), ("yogurt", 20, "g", 1)]),

    ("chicken_katsu", "Chicken Katsu (cotoletta croccante)", "giapponese", 25, 2, "cena", ["croccante", "proteica"], 590,
     "1. Batti le fettine di pollo allo stesso spessore e salale.\n2. Passale in farina, uovo sbattuto e pangrattato/panko.\n3. Cuoci in padella con olio finché sono dorate e croccanti, poi tagliale a strisce e servi con cavolo fine e riso.",
     [("pollo", 280, "g", 0), ("pangrattato", 80, "g", 0), ("uova", 1, "pz", 0), ("farina", 30, "g", 0), ("olio", 3, "cucchiai", 0), ("cavolo", 100, "g", 1), ("riso", 120, "g", 1)]),

    ("edamame_saltati", "Edamame saltati con aglio e sesamo", "giapponese", 10, 2, "snack", ["veloce", "vegetariana"], 240,
     "1. Sbollenta gli edamame per 4 minuti e scolali bene.\n2. Saltali 2 minuti in padella con olio di sesamo, aglio, peperoncino e salsa di soia.\n3. Completa con semi di sesamo tostati.",
     [("edamame", 250, "g", 0), ("salsa_soia", 1, "cucchiai", 0), ("olio_sesamo", 1, "cucchiaini", 0), ("aglio", 1, "spicchi", 0), ("peperoncino", 1, "qb", 1), ("sesamo", 1, "cucchiaini", 1)]),

    ("zuppa_miso", "Zuppa di miso con tofu e cipollotto", "giapponese", 10, 2, "cena", ["leggera", "veloce"], 160,
     "1. Porta a leggero bollore il brodo con dadini di tofu e striscioline di alga nori.\n2. Abbassa la fiamma al minimo e sciogli la pasta di miso in un mestolino prima di unirla.\n3. Spegni subito e aggiungi cipollotto fresco a rondelle.",
     [("brodo", 500, "ml", 0), ("miso", 2, "cucchiai", 0), ("tofu", 120, "g", 0), ("cipollotto", 1, "pz", 0), ("alga_nori", 1, "fogli", 1)]),

    ("salmone_teriyaki", "Salmone glassato teriyaki con broccoli", "giapponese", 20, 2, "cena", ["proteica", "omega3"], 540,
     "1. Cuoci i broccoli al vapore o sbollentali 4 minuti.\n2. Rosola i filetti di salmone 3 minuti per lato.\n3. Versa salsa di soia, aceto di riso/mirin e miele in padella per glassare il salmone e servi con riso e broccoli.",
     [("salmone", 280, "g", 0), ("salsa_soia", 2, "cucchiai", 0), ("aceto_riso", 1, "cucchiai", 0), ("miele", 1, "cucchiai", 0), ("broccoli", 180, "g", 0), ("riso", 120, "g", 1)]),

    # =========================================================================
    # CUCINA CINESE (10 ricette)
    # =========================================================================
    ("riso_cantonese", "Riso alla cantonese", "cinese", 20, 2, "pranzo", ["classica", "veloce"], 560,
     "1. Cuoci il riso e lascialo asciugare bene (meglio se freddo del giorno prima).\n2. Strapazza le uova in padella e tienile da parte; rosola piselli e prosciutto a dadini.\n3. Salta il riso a fuoco alto con salsa di soia e olio di sesamo, riunisci le uova e aggiungi cipollotto.",
     [("riso", 180, "g", 0), ("uova", 2, "pz", 0), ("piselli", 100, "g", 0), ("prosciutto", 80, "g", 0), ("salsa_soia", 2, "cucchiai", 0), ("olio_sesamo", 1, "cucchiaini", 1), ("cipollotto", 1, "pz", 1)]),

    ("pollo_mandorle", "Pollo alle mandorle", "cinese", 22, 2, "cena", ["classica", "proteica"], 540,
     "1. Tosta le mandorle in padella asciutta e tienile da parte.\n2. Infarina leggermente i bocconcini di pollo nell'amido di mais e rosolali con zenzero e aglio.\n3. Aggiungi salsa di soia, un mestolino d'acqua e le mandorle tostate; cuoci 3 minuti finché la salsa si lucida.",
     [("pollo", 300, "g", 0), ("mandorle", 60, "g", 0), ("salsa_soia", 3, "cucchiai", 0), ("amido_mais", 1, "cucchiai", 0), ("zenzero", 1, "cm", 0), ("aglio", 1, "spicchi", 0), ("riso", 140, "g", 1)]),

    ("manzo_broccoli", "Manzo saltato con broccoli", "cinese", 20, 2, "cena", ["proteica", "veloce"], 520,
     "1. Taglia il manzo a striscioline e marinalo 10 minuti con salsa di soia e amido di mais.\n2. Sbollenta le cimette di broccoli 3 minuti.\n3. Salta il manzo a fuoco alto con aglio e zenzero, unisci i broccoli e una salsa di soia + poco brodo; servi caldo.",
     [("manzo", 280, "g", 0), ("broccoli", 250, "g", 0), ("salsa_soia", 3, "cucchiai", 0), ("amido_mais", 1, "cucchiai", 0), ("aglio", 2, "spicchi", 0), ("zenzero", 1, "cm", 1), ("olio_sesamo", 1, "cucchiaini", 1)]),

    ("chow_mein", "Chow Mein (noodles saltati con verdure)", "cinese", 18, 2, "pranzo", ["veloce"], 530,
     "1. Cuoci i noodles e scolali bene.\n2. Salta in wok o padella larga cavolo, carota, germogli e cipollotto a fuoco vivace.\n3. Aggiungi i noodles, salsa di soia, salsa di ostriche/pesce e olio di sesamo; salta 2 minuti.",
     [("noodles_riso", 180, "g", 0), ("cavolo", 120, "g", 0), ("carota", 1, "pz", 0), ("salsa_soia", 3, "cucchiai", 0), ("olio_sesamo", 1, "cucchiaini", 0), ("germogli", 80, "g", 1), ("cipollotto", 1, "pz", 1), ("salsa_pesce", 1, "cucchiai", 1)]),

    ("mapo_tofu", "Mapo Tofu piccante casalingo", "cinese", 22, 2, "cena", ["piccante", "comfort"], 470,
     "1. Rosola il maiale/manzo macinato con aglio, zenzero e peperoncino.\n2. Aggiungi salsa di soia, pasta di miso/gochujang e brodo, poi adagia delicatamente i cubetti di tofu.\n3. Cuoci 6 minuti, addensa con un cucchiaino di amido di mais sciolto in acqua e servi su riso.",
     [("tofu", 300, "g", 0), ("maiale", 150, "g", 0), ("salsa_soia", 2, "cucchiai", 0), ("aglio", 2, "spicchi", 0), ("zenzero", 1, "cm", 0), ("peperoncino", 1, "qb", 0), ("brodo", 200, "ml", 0), ("amido_mais", 1, "cucchiai", 1), ("cipollotto", 1, "pz", 1)]),

    ("pollo_agrodolce", "Pollo in agrodolce con peperoni", "cinese", 25, 2, "cena", ["classica"], 580,
     "1. Passa i cubetti di pollo nell'amido di mais e rosolali finché sono dorati.\n2. Salta peperoni e cipolla a quadrotti per 4 minuti.\n3. Aggiungi la salsa agrodolce (pomodoro, aceto di riso, zucchero, salsa di soia) e fai glassare il pollo 3 minuti.",
     [("pollo", 300, "g", 0), ("peperone", 1, "pz", 0), ("cipolla", 1, "pz", 0), ("pomodoro", 100, "g", 0), ("aceto_riso", 2, "cucchiai", 0), ("zucchero", 2, "cucchiai", 0), ("salsa_soia", 2, "cucchiai", 0), ("amido_mais", 2, "cucchiai", 0)]),

    ("cetrioli_marinati", "Cetrioli schiacciati piccanti (Pai Huang Gua)", "cinese", 10, 2, "snack", ["zero-fuochi", "fresca"], 140,
     "1. Schiaccia i cetrioli col lato piatto del coltello e tagliali a tocchetti grossolani; sala 5 minuti e scola l'acqua.\n2. Condisci con aglio tritato, aceto di riso, salsa di soia, olio di sesamo e peperoncino.\n3. Completa con semi di sesamo.",
     [("cetriolo", 2, "pz", 0), ("aglio", 2, "spicchi", 0), ("aceto_riso", 2, "cucchiai", 0), ("salsa_soia", 2, "cucchiai", 0), ("olio_sesamo", 1, "cucchiaini", 0), ("peperoncino", 1, "qb", 1), ("sesamo", 1, "cucchiaini", 1)]),

    ("zuppa_agropiccante", "Zuppa agro-piccante cinese", "cinese", 20, 2, "cena", ["leggera", "piccante"], 260,
     "1. Porta a bollore il brodo con funghi affettati, striscioline di tofu e zenzero.\n2. Aggiungi aceto di riso, salsa di soia e pepe/peperoncino.\n3. Addensa leggermente con amido di mais e versa a filo l'uovo sbattuto mescolando per creare i filamenti.",
     [("brodo", 600, "ml", 0), ("tofu", 120, "g", 0), ("funghi", 100, "g", 0), ("uova", 1, "pz", 0), ("aceto_riso", 2, "cucchiai", 0), ("salsa_soia", 2, "cucchiai", 0), ("amido_mais", 1, "cucchiai", 0), ("peperoncino", 1, "qb", 1)]),

    ("uova_pomodoro_cinese", "Uova strapazzate con pomodoro alla cinese", "cinese", 12, 2, "cena", ["veloce", "comfort"], 360,
     "1. Cuoci le uova sbattute in padella calda lasciandole morbide e mettile da parte.\n2. Salta i pomodori a spicchi con cipollotto, un pizzico di zucchero e sale finché rilasciano il succo.\n3. Riunisci le uova 1 minuto e servi sopra riso bianco.",
     [("uova", 4, "pz", 0), ("pomodoro", 280, "g", 0), ("cipollotto", 2, "pz", 0), ("zucchero", 1, "cucchiai", 0), ("olio", 2, "cucchiai", 0), ("riso", 140, "g", 1)]),

    ("maiale_cavolo", "Maiale saltato con cavolo e zenzero", "cinese", 18, 2, "cena", ["veloce", "proteica"], 490,
     "1. Salta il maiale a fettine sottili con aglio e zenzero finché rosola.\n2. Aggiungi il cavolo a listarelle e salta a fuoco vivo 4 minuti.\n3. Sfuma con salsa di soia e olio di sesamo.",
     [("maiale", 260, "g", 0), ("cavolo", 220, "g", 0), ("salsa_soia", 2, "cucchiai", 0), ("zenzero", 1, "cm", 0), ("aglio", 1, "spicchi", 0), ("olio_sesamo", 1, "cucchiaini", 1)]),

    # =========================================================================
    # CUCINA COREANA (8 ricette)
    # =========================================================================
    ("bibimbap_semplice", "Bibimbap semplificato", "coreana", 25, 2, "pranzo", ["bilanciata", "colorata"], 610,
     "1. Cuoci il riso e mettilo sul fondo di due ciotole capienti.\n2. Salta separatamente (o in sequenza) spinaci, carote a julienne, zucchine e manzo con aglio e salsa di soia.\n3. Disponi tutto a spicchi sul riso, aggiungi un uovo all'occhio di bue al centro e un cucchiaio di gochujang.",
     [("riso", 160, "g", 0), ("manzo", 180, "g", 0), ("uova", 2, "pz", 0), ("spinaci", 100, "g", 0), ("carota", 1, "pz", 0), ("zucchina", 1, "pz", 0), ("gochujang", 2, "cucchiai", 0), ("olio_sesamo", 1, "cucchiaini", 0), ("salsa_soia", 2, "cucchiai", 0)]),

    ("kimchi_fried_rice", "Kimchi Fried Rice (Kimchi Bokkeumbap)", "coreana", 15, 2, "pranzo", ["veloce", "piccante"], 540,
     "1. Salta il kimchi tritato in padella con olio di sesamo e cipollotto per 3 minuti.\n2. Aggiungi il riso cotto, un cucchiaio di salsa di soia e uno di gochujang; schiaccia leggermente per creare crosticina.\n3. Servi con un uovo fritto sopra e alga nori sbriciolata.",
     [("riso", 180, "g", 0), ("kimchi", 180, "g", 0), ("uova", 2, "pz", 0), ("salsa_soia", 1, "cucchiai", 0), ("olio_sesamo", 1, "cucchiaini", 0), ("gochujang", 1, "cucchiai", 1), ("cipollotto", 1, "pz", 1), ("alga_nori", 1, "fogli", 1)]),

    ("bulgogi_manzo", "Bulgogi di manzo marinato", "coreana", 25, 2, "cena", ["proteica", "classica"], 580,
     "1. Marina le fettine sottili di manzo per 15 minuti con salsa di soia, aglio, zenzero, olio di sesamo, miele/zucchero e mela grattugiata.\n2. Cuoci in padella rovente con cipolla a fette per 5 minuti.\n3. Servi con riso, cipollotto e semi di sesamo.",
     [("manzo", 300, "g", 0), ("salsa_soia", 3, "cucchiai", 0), ("olio_sesamo", 2, "cucchiaini", 0), ("aglio", 2, "spicchi", 0), ("cipolla", 1, "pz", 0), ("miele", 1, "cucchiai", 0), ("mela", 1, "pz", 1), ("riso", 150, "g", 1), ("sesamo", 1, "cucchiaini", 1)]),

    ("tteokbokki_casalinghi", "Tteokbokki piccanti (gnocchi di riso coreani)", "coreana", 20, 2, "cena", ["piccante", "comfort"], 520,
     "1. Sciogli gochujang, salsa di soia e zucchero nel brodo caldo in padella larga.\n2. Aggiungi i tteok (o gnocchi di patate sodi in emergenza) e il cipollotto a pezzi.\n3. Cuoci 10 minuti mescolando finché la salsa diventa lucida e densa; completa con uovo sodo e sesamo.",
     [("tteok", 300, "g", 0), ("gochujang", 2, "cucchiai", 0), ("brodo", 350, "ml", 0), ("salsa_soia", 1, "cucchiai", 0), ("zucchero", 1, "cucchiai", 0), ("cipollotto", 2, "pz", 0), ("uova", 2, "pz", 1), ("sesamo", 1, "cucchiaini", 1)]),

    ("pajeon_cipollotto", "Pajeon (pancake salato coreano al cipollotto)", "coreana", 15, 2, "snack", ["veloce", "croccante"], 380,
     "1. Mescola farina, amido di mais, uovo, acqua fredda e sale fino a ottenere una pastella fluida.\n2. Disponi i cipollotti tagliati a bastoncini in padella unta e versa sopra la pastella.\n3. Cuoci 4 minuti per lato finché è dorato e croccante; servi con salsa di soia e aceto di riso.",
     [("cipollotto", 5, "pz", 0), ("farina", 100, "g", 0), ("uova", 1, "pz", 0), ("amido_mais", 2, "cucchiai", 0), ("olio", 2, "cucchiai", 0), ("salsa_soia", 2, "cucchiai", 1), ("aceto_riso", 1, "cucchiai", 1)]),

    ("pollo_coreano_piccante", "Pollo croccante piccante coreano (Yangnyeom)", "coreana", 25, 2, "cena", ["piccante", "croccante"], 610,
     "1. Infarina i bocconcini di pollo nell'amido di mais e rosolali in padella finché sono molto croccanti.\n2. A parte scalda gochujang, miele, salsa di soia, aceto di riso e aglio.\n3. Glassa il pollo nella salsa e completa con semi di sesamo e cipollotto.",
     [("pollo", 300, "g", 0), ("amido_mais", 3, "cucchiai", 0), ("gochujang", 2, "cucchiai", 0), ("miele", 2, "cucchiai", 0), ("salsa_soia", 1, "cucchiai", 0), ("aglio", 2, "spicchi", 0), ("olio", 3, "cucchiai", 0), ("sesamo", 1, "cucchiaini", 1)]),

    ("noodles_sesamo_coreani", "Noodles veloci al sesamo e gochujang", "coreana", 12, 1, "pranzo", ["veloce", "piccante"], 490,
     "1. Cuoci gli spaghetti/noodles e scolali.\n2. Mescola in ciotola gochujang, salsa di soia, olio di sesamo, aceto di riso e aglio.\n3. Condisci i noodles e guarnisci con cetriolo a julienne, uovo e sesamo.",
     [("ramen", 100, "g", 0), ("gochujang", 1, "cucchiai", 0), ("salsa_soia", 1, "cucchiai", 0), ("olio_sesamo", 1, "cucchiaini", 0), ("aceto_riso", 1, "cucchiai", 0), ("cetriolo", 1, "pz", 1), ("uova", 1, "pz", 1)]),

    ("mayak_eggs", "Uova marinate alla soia (Mayak Eggs)", "coreana", 15, 2, "snack", ["proteica", "meal-prep"], 320,
     "1. Cuoci le uova per 6 minuti e mezzo, raffreddale e sgusciale.\n2. Mescola salsa di soia, acqua, miele, aglio tritato, cipollotto, peperoncino e sesamo.\n3. Lascia marinare le uova in frigo (anche 2 ore) e servile su riso caldo.",
     [("uova", 4, "pz", 0), ("salsa_soia", 4, "cucchiai", 0), ("miele", 1, "cucchiai", 0), ("aglio", 2, "spicchi", 0), ("cipollotto", 2, "pz", 0), ("sesamo", 1, "cucchiaini", 1), ("peperoncino", 1, "qb", 1)]),

    # =========================================================================
    # CUCINA THAI & VIETNAMITA (7 ricette)
    # =========================================================================
    ("pad_thai", "Pad Thai con pollo o gamberi", "thai_viet", 25, 2, "cena", ["classica", "bilanciata"], 610,
     "1. Ammolla i noodles di riso in acqua calda per 8 minuti e scolali.\n2. Prepara la salsa mescolando salsa di pesce, succo di lime, zucchero e un cucchiaio di salsa di soia.\n3. Salta aglio, pollo o gamberi, sposta di lato e strapazza le uova; aggiungi noodles, salsa e germogli.\n4. Servi con arachidi tritate, cipollotto e spicchi di lime.",
     [("noodles_riso", 180, "g", 0), ("gamberi", 200, "g", 0), ("uova", 2, "pz", 0), ("lime", 1, "pz", 0), ("salsa_pesce", 2, "cucchiai", 0), ("zucchero", 1, "cucchiai", 0), ("arachidi", 35, "g", 0), ("germogli", 80, "g", 1), ("cipollotto", 2, "pz", 1)]),

    ("curry_verde_thai", "Curry verde Thai con pollo e latte di cocco", "thai_viet", 25, 2, "cena", ["cremosa", "piccante"], 620,
     "1. Rosola la pasta di curry verde in padella con un cucchiaio di parte densa del latte di cocco.\n2. Aggiungi pollo a bocconcini, zucchina e peperone e rosola 3 minuti.\n3. Versa il resto del latte di cocco e salsa di pesce, cuoci 12 minuti; completa con basilico e lime e servi con riso.",
     [("pollo", 280, "g", 0), ("latte_cocco", 300, "ml", 0), ("pasta_curry", 2, "cucchiai", 0), ("zucchina", 1, "pz", 0), ("peperone", 1, "pz", 0), ("riso", 150, "g", 0), ("salsa_pesce", 1, "cucchiai", 1), ("lime", 1, "pz", 1), ("basilico", 8, "foglie", 1)]),

    ("curry_rosso_gamberi", "Curry rosso Thai con gamberi", "thai_viet", 20, 2, "cena", ["veloce", "cremosa"], 560,
     "1. Scalda la pasta di curry rosso con aglio e zenzero.\n2. Versa il latte di cocco e aggiungi carote e peperone a striscioline per 6 minuti.\n3. Unisci i gamberi per gli ultimi 4 minuti, profuma con lime e coriandolo e servi con riso.",
     [("gamberi", 260, "g", 0), ("latte_cocco", 300, "ml", 0), ("pasta_curry", 2, "cucchiai", 0), ("peperone", 1, "pz", 0), ("riso", 150, "g", 0), ("lime", 1, "pz", 1), ("coriandolo", 6, "foglie", 1)]),

    ("riso_fritto_thai", "Riso fritto Thai (Khao Pad)", "thai_viet", 18, 2, "pranzo", ["veloce", "svuotafrigo"], 550,
     "1. Salta aglio e cipolla a fuoco vivo, aggiungi pollo o gamberi e cuoci 3 minuti.\n2. Sposta di lato, strapazza le uova, poi unisci riso cotto freddo, salsa di soia e salsa di pesce.\n3. Completa con cipollotto, cetriolo a fette a lato e succo di lime.",
     [("riso", 180, "g", 0), ("uova", 2, "pz", 0), ("pollo", 180, "g", 0), ("salsa_soia", 2, "cucchiai", 0), ("salsa_pesce", 1, "cucchiai", 0), ("lime", 1, "pz", 0), ("cipollotto", 2, "pz", 1), ("cetriolo", 1, "pz", 1)]),

    ("pho_veloce", "Pho veloce vietnamita di manzo", "thai_viet", 25, 2, "cena", ["comfort", "leggera"], 490,
     "1. Fai sobbollire il brodo per 12 minuti con cipolla abbrustolita, zenzero a fette e salsa di pesce.\n2. Cuoci i noodles di riso e disponili in ciotole con fettine sottilissime di manzo.\n3. Versa sopra il brodo bollente (cuoce il manzo all'istante) e guarnisci con germogli, lime, cipollotto e coriandolo.",
     [("noodles_riso", 160, "g", 0), ("manzo", 200, "g", 0), ("brodo", 700, "ml", 0), ("zenzero", 2, "cm", 0), ("cipolla", 1, "pz", 0), ("salsa_pesce", 2, "cucchiai", 0), ("lime", 1, "pz", 1), ("germogli", 60, "g", 1), ("coriandolo", 6, "foglie", 1)]),

    ("pad_kra_pao", "Pollo al basilico piccante (Pad Kra Pao)", "thai_viet", 15, 2, "pranzo", ["veloce", "piccante"], 560,
     "1. Salta aglio e peperoncino a fuoco alto in padella.\n2. Aggiungi il pollo tritato o a dadini piccoli e rosola 5 minuti.\n3. Condisci con salsa di soia, salsa di pesce e un pizzico di zucchero; spegni e incorpora abbondante basilico.\n4. Servi su riso caldo con un uovo fritto croccante.",
     [("pollo", 280, "g", 0), ("riso", 160, "g", 0), ("basilico", 20, "foglie", 0), ("aglio", 3, "spicchi", 0), ("peperoncino", 1, "qb", 0), ("salsa_soia", 2, "cucchiai", 0), ("salsa_pesce", 1, "cucchiai", 0), ("uova", 2, "pz", 1)]),

    ("involtini_vietnamiti", "Involtini freschi vietnamiti (Goi Cuon)", "thai_viet", 20, 2, "pranzo", ["zero-fuochi", "fresca"], 370,
     "1. Cuoci i noodles di riso e raffreddali; affetta carota e cetriolo a fiammifero.\n2. Immergi un foglio di carta di riso in acqua tiepida 10 secondi e stendilo.\n3. Farcisci con noodles, gamberi cotti (o tofu), verdure e coriandolo/menta e arrotola stretto.\n4. Servi con salsa al burro d'arachidi, soia e lime.",
     [("carta_riso", 6, "pz", 0), ("noodles_riso", 80, "g", 0), ("gamberi", 160, "g", 0), ("carota", 1, "pz", 0), ("cetriolo", 1, "pz", 0), ("burro_arachidi", 2, "cucchiai", 1), ("salsa_soia", 1, "cucchiai", 1), ("lime", 1, "pz", 1), ("coriandolo", 8, "foglie", 1)]),
]


# Metadati realistici per listino base (Italia) e macro per 100g/100ml (o per pz):
# id: (price_per_base_unit, base_unit, kcal_100, protein_100, carbs_100, fat_100, unit_weight_g)
# base_unit: "kg" | "l" | "pz"
# unit_weight_g: peso in grammi/ml di 1 unità quando unit_default è "pz"/"cucchiai"/"spicchi"/"fette"/"scatolette"/ecc.
INGREDIENT_META = {
    "pasta": (2.20, "kg", 355, 13.0, 72.0, 1.5, 1),
    "riso": (3.20, "kg", 350, 7.0, 78.0, 0.7, 1),
    "riso_sushi": (4.80, "kg", 355, 6.5, 79.0, 0.6, 1),
    "gnocchi": (4.20, "kg", 155, 3.8, 33.0, 0.5, 1),
    "lasagne": (5.50, "kg", 350, 12.5, 70.0, 2.0, 1),
    "uova": (0.35, "pz", 143, 12.6, 0.7, 9.5, 60),
    "pomodoro": (2.60, "kg", 26, 1.2, 4.5, 0.2, 1),
    "olio": (9.50, "l", 884, 0.0, 0.0, 100.0, 12),
    "aglio": (6.50, "kg", 149, 6.4, 33.0, 0.5, 5),
    "cipolla": (1.80, "kg", 40, 1.1, 9.3, 0.1, 110),
    "parmigiano": (22.00, "kg", 402, 33.0, 0.0, 29.0, 1),
    "pecorino": (24.00, "kg", 392, 26.0, 0.2, 32.0, 1),
    "mozzarella": (10.50, "kg", 253, 18.7, 1.0, 19.5, 1),
    "ricotta": (6.50, "kg", 146, 8.8, 3.5, 10.9, 1),
    "mascarpone": (11.50, "kg", 415, 4.5, 3.0, 42.0, 1),
    "burro": (11.00, "kg", 717, 0.8, 0.1, 81.0, 1),
    "latte": (1.45, "l", 46, 3.3, 4.9, 1.6, 1),
    "yogurt": (6.50, "kg", 65, 10.0, 3.6, 0.5, 1),
    "tonno": (1.45, "pz", 190, 25.0, 0.0, 9.5, 80),
    "pollo": (10.90, "kg", 110, 23.0, 0.0, 1.5, 1),
    "manzo": (15.50, "kg", 165, 22.0, 0.0, 8.5, 1),
    "maiale": (10.50, "kg", 175, 21.0, 0.0, 10.0, 1),
    "guanciale": (18.50, "kg", 655, 10.0, 0.0, 69.0, 1),
    "prosciutto": (22.00, "kg", 145, 21.0, 0.5, 6.5, 1),
    "salmone": (24.00, "kg", 208, 20.4, 0.0, 13.4, 1),
    "pesce_bianco": (16.50, "kg", 92, 19.5, 0.0, 1.3, 1),
    "gamberi": (22.00, "kg", 99, 24.0, 0.2, 0.3, 1),
    "tofu": (8.50, "kg", 125, 13.0, 2.0, 7.0, 1),
    "zucchina": (2.40, "kg", 17, 1.2, 3.1, 0.3, 180),
    "melanzana": (2.50, "kg", 25, 1.0, 5.9, 0.2, 260),
    "peperone": (3.20, "kg", 26, 0.9, 6.0, 0.3, 170),
    "patata": (1.60, "kg", 77, 2.0, 17.5, 0.1, 1),
    "carota": (1.70, "kg", 41, 0.9, 9.6, 0.2, 80),
    "sedano": (2.50, "kg", 16, 0.7, 3.0, 0.2, 40),
    "spinaci": (5.50, "kg", 23, 2.9, 3.6, 0.4, 1),
    "broccoli": (3.20, "kg", 34, 2.8, 6.6, 0.4, 1),
    "cetriolo": (2.20, "kg", 15, 0.7, 3.6, 0.1, 180),
    "cavolo": (1.80, "kg", 25, 1.3, 5.8, 0.1, 1),
    "funghi": (6.50, "kg", 22, 3.1, 3.3, 0.3, 1),
    "piselli": (4.20, "kg", 81, 5.4, 14.5, 0.4, 1),
    "edamame": (7.50, "kg", 122, 11.9, 8.9, 5.2, 1),
    "germogli": (6.00, "kg", 30, 3.0, 5.9, 0.2, 1),
    "ceci": (3.20, "kg", 120, 7.0, 18.0, 2.0, 1),
    "lenticchie": (3.40, "kg", 116, 9.0, 20.0, 0.4, 1),
    "fagioli": (3.20, "kg", 110, 7.5, 19.0, 0.5, 1),
    "pane": (4.50, "kg", 265, 9.0, 49.0, 3.2, 35),
    "piadina": (0.65, "pz", 315, 7.5, 50.0, 9.0, 110),
    "farina": (1.30, "kg", 364, 10.0, 76.0, 1.0, 1),
    "amido_mais": (5.50, "kg", 381, 0.3, 91.0, 0.1, 10),
    "pangrattato": (4.00, "kg", 395, 13.0, 72.0, 5.3, 1),
    "avena": (3.20, "kg", 389, 16.9, 66.3, 6.9, 1),
    "savoiardi": (7.50, "kg", 380, 8.5, 76.0, 4.0, 1),
    "caffe": (1.80, "l", 2, 0.1, 0.0, 0.0, 1),
    "cacao": (14.00, "kg", 228, 19.6, 57.9, 13.7, 10),
    "zucchero": (1.50, "kg", 387, 0.0, 100.0, 0.0, 12),
    "miele": (12.00, "kg", 304, 0.3, 82.4, 0.0, 15),
    "lievito_dolci": (18.00, "kg", 53, 0.0, 27.0, 0.0, 4),
    "banana": (1.90, "kg", 89, 1.1, 22.8, 0.3, 120),
    "mela": (2.20, "kg", 52, 0.3, 13.8, 0.2, 160),
    "limone": (2.50, "kg", 29, 1.1, 9.3, 0.3, 90),
    "lime": (4.80, "kg", 30, 0.7, 10.5, 0.2, 65),
    "burro_arachidi": (9.50, "kg", 588, 25.0, 20.0, 50.0, 16),
    "arachidi": (8.00, "kg", 567, 25.8, 16.1, 49.2, 1),
    "mandorle": (16.50, "kg", 579, 21.2, 21.6, 49.9, 1),
    "pesto": (16.00, "kg", 450, 5.0, 6.0, 45.0, 1),
    "brodo": (1.60, "l", 8, 0.5, 1.0, 0.2, 1),
    "vino_bianco": (4.50, "l", 82, 0.1, 2.6, 0.0, 1),
    "aceto": (2.80, "l", 20, 0.0, 0.9, 0.0, 12),
    "sale": (0.80, "kg", 0, 0.0, 0.0, 0.0, 2),
    "pepe": (28.00, "kg", 251, 10.4, 64.0, 3.3, 1),
    "peperoncino": (25.00, "kg", 282, 12.0, 56.0, 14.0, 1),
    "origano": (24.00, "kg", 265, 9.0, 68.0, 4.3, 1),
    "basilico": (18.00, "kg", 23, 3.2, 2.7, 0.6, 1),
    "zafferano": (1.80, "pz", 310, 11.4, 65.4, 5.9, 0.2),
    "salsa_soia": (7.50, "l", 53, 8.1, 4.9, 0.6, 15),
    "zenzero": (6.50, "kg", 80, 1.8, 17.8, 0.8, 10),
    "cipollotto": (4.50, "kg", 32, 1.8, 7.3, 0.2, 25),
    "olio_sesamo": (18.00, "l", 884, 0.0, 0.0, 100.0, 5),
    "sesamo": (14.00, "kg", 573, 17.7, 23.4, 49.7, 4),
    "aceto_riso": (8.50, "l", 35, 0.0, 8.0, 0.0, 15),
    "miso": (14.00, "kg", 199, 11.7, 26.5, 6.0, 15),
    "latte_cocco": (4.80, "l", 185, 2.0, 3.0, 18.5, 1),
    "pasta_curry": (16.00, "kg", 140, 3.5, 16.0, 7.0, 15),
    "ramen": (7.50, "kg", 350, 11.0, 70.0, 2.5, 1),
    "udon": (6.80, "kg", 145, 3.8, 30.0, 0.6, 1),
    "noodles_riso": (7.20, "kg", 360, 6.0, 80.0, 0.8, 1),
    "carta_riso": (0.20, "pz", 330, 1.0, 81.0, 0.2, 10),
    "alga_nori": (0.35, "pz", 35, 5.8, 5.1, 0.3, 3),
    "kimchi": (12.00, "kg", 20, 1.1, 2.4, 0.5, 1),
    "gochujang": (14.50, "kg", 220, 4.5, 46.0, 2.0, 18),
    "tteok": (8.50, "kg", 220, 4.2, 49.0, 0.5, 1),
    "salsa_pesce": (9.50, "l", 35, 5.1, 3.6, 0.0, 15),
    "coriandolo": (18.00, "kg", 23, 2.1, 3.7, 0.5, 1),
}
