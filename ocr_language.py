"""Languages of the documents: what the text rules need to know about each one.

The recognition model of PaddleOCR reads French and English alike; only the
text rules (``ocr_layout``, ``ocr_core``, the dictionaries of
``ocr_pipeline``) depend on the language: which dictionary tells a misread
word, which letters may carry an accent, which abbreviations end with a full
stop, which words never end a sentence.

``FRENCH`` and ``ENGLISH`` hold these data; ``detect`` tells the language of
a document from its text.  Standard library only, no I/O.
"""

import re
from dataclasses import dataclass


def _words(text):
    return frozenset(text.split())


@dataclass(frozen=True)
class Language:
    """Data of one language (see the comments of ``FRENCH``)."""

    code: str
    name: str
    main_dictionaries: tuple    # enchant-2 dictionaries: groups of which the first one installed is used
    other_dictionaries: tuple   # of the other language, for its words in a document of this one
    grammatical_words: frozenset
    dot_abbreviations: frozenset
    glue_words: frozenset
    speck_after_word: re.Pattern
    letters: frozenset
    accent_groups: tuple
    stain_letters: str
    sentence_words: frozenset
    extra_words: frozenset = frozenset()
    confusions: tuple = ()
    hyphen_tails: frozenset = frozenset()
    compound_parts: bool = False


_FRENCH_DICTIONARIES = ("fr_CH", "fr_FR", "fr")

FRENCH = Language(
    code="fr",
    name="French",
    main_dictionaries=(_FRENCH_DICTIONARIES,),
    other_dictionaries=(("en_US", "en_GB"),),
    # Words that tell the language of a document (detect): frequent in it,
    # and no word of the other languages counted.
    grammatical_words=_words("""
        le la les des du de et à au aux un une est dans pour par sur avec que qui ce cette ces vous nous votre notre
        sont ne pas il elle ils elles être ou où leur leurs son sa ses plus aucun tout tous toute toutes ainsi
        """),
    # Specks of a very damaged page read as full stops between two words
    # (“qui.suit”, “pour.la”, “saison. d'estivage”, “pour . la”).  A full
    # stop is followed by a capital, unless it ends an abbreviation (“etc.
    # et”, “le 12 sept. prochain”, “Montant max. autorisé”); glued between
    # two words, it belongs to an address, a file name or a name
    # (“budget.final”, “beta.test”), unless one of the two words is a
    # function word (glue_words), which never joins a name (“qui.suit”,
    # “l'état.des”).
    dot_abbreviations=_words("""
        etc env cf resp ex vol chap fig réf ref tél tel art al let min max moy tot ca approx no nos nr st
        ste mme mmes mlle mlles mm dr prof pr ing dipl lic iur méd med phil adj suppl ibid op cit loc id sqq
        suiv ch av rte bd pl imp sq ann fasc éd ed coll dir trad vs hab gr fin cons dép dep dpt mio mia mrd
        janv jan févr fév fevr fev avr juil sept oct nov déc dec lu ma me je ve sa di cant féd fed mun adm
        admin dépt sect cat cap part pce pces exs pp ss vols
        """),
    glue_words=_words("""
        le la les l un une des du de d au aux à ce cet cette ces chaque son sa ses leur leurs mon ma mes ton ta tes
        notre nos votre vos qui que qu quoi dont où et ou mais ni car donc si en dans par pour sur sous avec sans
        selon dès vers chez entre contre depuis pendant avant après lors il ils elle elles on nous vous je tu me te
        se lui y ne pas plus est sont a ont être avoir était étaient sera seront soit fait peut peuvent doit
        doivent tout tous toute toutes
        """),
    # An article, “à” / “de” and their contractions, or “et”, is always
    # followed by a word: a full stop just after one is a speck.  Not in an
    # address (“jean.de.la”, “de.wikipedia.org”, a mail) nor after a hyphen
    # (“Prenez-les.”) or an apostrophe.
    speck_after_word=re.compile(r"(?<![\w'’.\-@/])(à|au|aux|de|des|du|la|le|les|et)\.(?!\.)(\s*)(?=(\S*))"),
    # “ä” and “ö” are not French letters: German and Nordic names (“Bär”,
    # “Mörel”), or a stain.
    letters=frozenset("abcdefghijklmnopqrstuvwxyzàâéèêëîïôùûüÿçœæ"),
    # Accents misread on a degraded scan (“survéillance”, “lièu”, “Auçune”):
    # each letter may be replaced by another accent of the same letter.
    accent_groups=("aàâ", "eéèêë", "iîï", "oô", "uùûü", "cç", "yÿ"),
    stain_letters="abcdefghijklmnopqrstuvwxyzàâéèêëîïôùûç",
    # Grammatical words that start sentences (adverbs, conjunctions,
    # prepositions, pronouns, determiners): a capitalised word misread at the
    # start of a sentence may become one of them whatever its length
    # (“Depuls 2020” → “Depuis 2020”, “Mals la salle” → “Mais la
    # salle”, “Cecl concerne” → “Ceci concerne”), the other conditions
    # being met.  A closed list: other short words may be names.
    sentence_words=_words("""
        afin ailleurs ainsi alors après au aucun aucune aussi autant autour aux avant avec beaucoup bien bref car ce ceci
        cela celle celles celui certes ces cet cette ceux chacun chaque chez comme comment contre dans de depuis des dès
        donc dont du durant elle elles en encore enfin ensuite entre environ et eux hier ici il ils jamais je la le les
        leur leurs lors lorsque mais malgré même moins ni non nos notre nous on or où oui outre par parmi pas pendant
        peu plus plutôt pour pourquoi pourtant puis puisque quand que quel quelle quelles quels qui quoi rien sans sauf
        selon seul seule si sinon soit sous souvent sur tant tous tout toute toutes très trop un une vers voici voilà
        voire vos votre vous
        """),
)

ENGLISH = Language(
    code="en",
    name="English",
    # Both spellings are accepted (“colour” and “color”).
    main_dictionaries=(("en_US",), ("en_GB",)),
    other_dictionaries=(_FRENCH_DICTIONARIES,),
    grammatical_words=_words("""
        the and of to is are for with that this these those from by be been have has had not you your we our they their
        it its which shall would should could may must can if when where who what there here he she his her than then
        """),
    # A full stop is followed by a capital, unless it ends an abbreviation
    # (“approx. five”, “the Finance Dept. will”).
    dot_abbreviations=_words("""
        etc vs cf approx dept est inc ltd co corp plc llc bros assoc jan feb mar apr jun jul aug sep sept oct nov dec
        mon tue tues wed thu thur thurs fri sat sun no nos vol vols ch chap fig figs sec secs art arts par para paras
        pp ed eds rev ref refs min mins max avg temp hr hrs wk wks yr yrs mo mos ft lb lbs oz gal sq cu tel ext fax st
        rd ave blvd apt bldg mr mrs ms dr prof hon gen gov sgt capt col lt maj jr sr esq al ibid op cit loc viz incl
        excl misc univ intl natl govt mgr asst attn cont def encl enc reg exp qty amt acct mfg resp abbr adj adv app
        dep div eq ex pt pts ser suppl
        """),
    glue_words=_words("""
        the a an of to in on at by for from with without into onto over under between through during before after about
        against within upon and or but nor so if as than that this these those which who whom whose what when where
        while because although unless until it its he she they them their his her our your my we you us him is are was
        were be been being am has have had do does did will would shall should can could may might must not no any all
        each every both either neither some such only also there here how why
        """),
    # “the”, “an”, “and” or a possessive is always followed by a word.
    speck_after_word=re.compile(r"(?<![\w'’.\-@/])(the|an|and|my|our|your|their)\.(?!\.)(\s*)(?=(\S*))"),
    # English needs no accent: a letter with one is a stain, unless the
    # word is borrowed (extra_words), known to the French dictionary, or a name.
    letters=frozenset("abcdefghijklmnopqrstuvwxyz"),
    accent_groups=(),
    stain_letters="abcdefghijklmnopqrstuvwxyz",
    # A letter often read for another one in English, besides the usual ones.
    confusions=(("j", "i"), ("h", "n"), ("n", "h"), ("b", "h")),
    # Ends of the compounds whose joined form is also in the dictionaries
    # (“follow-up”, “check-in”), when a line is cut at their hyphen.
    hyphen_tails=frozenset({"up", "in", "on", "by", "to", "off"}),
    compound_parts=True,
    sentence_words=_words("""
        a about above according after again against all almost already also although always among an and another any
        anyone anything are as at be because before being below besides between both but by can could despite did do does
        during each either else enough even every everyone everything except few finally first for from further given
        had has have he hence her here his how however if in indeed instead into is it its just last later least less let
        many may more moreover most much must my near neither never nevertheless next no nobody none nor not nothing now
        of off often on once one only or other others otherwise our out over own perhaps please rather several shall she
        should since so some somebody someone something sometimes soon still such than thank that the their them then
        there therefore these they this those though through throughout thus to today together too toward towards under
        unless unlike until up upon us usually very was we were what whatever when whenever where whereas wherever
        whether which while who whoever whom whose why will with within without would yes yet you your
        """),
    # Borrowed words that the English dictionaries may refuse, and prefixes
    # of compounds (“de-duplicate”, “co-worker”).
    extra_words=_words("""
        à apéritif attaché blasé brûlée café cafés canapé canapés château cliché clichés communiqué consommé coup crèche
        crème crêpe crêpes déclassé décolleté décor déjà dénouement détente doppelgänger début débutante éclair éclairs
        élan élite émigré entrée entrées entrepôt exposé façade façades fête fiancé fiancée flambé forté frappé jalapeño
        jalapeños maître matinée mêlée naïve naïvely naïveté née passé pâté piñata piqué précis première protégé protégés
        purée raison régime résumé résumés risqué rôle roué sauté señor señora smörgåsbord soirée soufflé soupçon tête
        touché über vis-à-vis voilà
        anti bi co de eco hyper inter intra meta micro mid mini mono multi non para poly post pre pro proto pseudo quasi
        re semi socio sub super tele trans tri ultra un uni
        """),
)
LANGUAGES = {language.code: language for language in (FRENCH, ENGLISH)}

# Grammatical words of other languages, so that a German or an Italian
# document is not taken for an English one: they keep the rules of French,
# which the tool has always applied to them.
_OTHER_WORDS = _words("""
    der die das und ist nicht mit den dem ein eine von für auf im zu sich auch werden wird bei oder aus nach
    il lo gli che di per non con una sono della nel più anche alla dei el los las y por para una del como se está
    het een van voor niet zijn wordt aan ook o os as um uma não em do da dos das ao
    """)
_WORD = re.compile(r"[^\W\d_]+")
# Fewer grammatical words than this tell nothing (a label, a plan, a form).
DETECTION_MIN_WORDS = 3


def detect(texts):
    """Language of a document, from its ``texts`` (one per page or per box).

    The language with the most grammatical words wins; ``FRENCH`` when the
    text says too little or is in a third language.
    """
    counts = {"fr": 0, "en": 0, "other": 0}
    for text in texts:
        for word in _WORD.findall(text.lower()):
            counts["fr"] += word in FRENCH.grammatical_words
            counts["en"] += word in ENGLISH.grammatical_words
            counts["other"] += word in _OTHER_WORDS
    if counts["en"] >= DETECTION_MIN_WORDS and counts["en"] > max(counts["fr"], counts["other"]):
        return ENGLISH
    return FRENCH
