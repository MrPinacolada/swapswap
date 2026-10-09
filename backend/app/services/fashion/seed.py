"""Сид словаря фраз моды v1 (§17.2, D-181): осмысленные пары «категория × значение оси» по ресёрчу
§2.2, без декартова произведения, плюс несколько стилей без категории. Дальше словарь правит
владелец в CRM («Мода» → «Словарь фраз»).

Идемпотентно: `ON CONFLICT (phrase_ru) DO NOTHING` — повторный сид не трогает ни правки CRM,
ни выключенные фразы, и не возвращает удалённые руками значения. Вызывается из `app/seed.py`
(старт API после миграций).

«Женские» стоит только у неоднозначных категорий (джинсы, брюки, куртка, ботинки и прочее, что
ищут и мужчины), одинаково в паре и в базовой фразе (ресёрч §2.2). Буква «е» вместо «ё»:
Wordstat их не различает, а вид фразы в CRM один.
"""

from __future__ import annotations

from typing import Final

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.fashion import FashionPhrase
from app.services.fashion import vocab

_C, _P, _F, _S, _L, _M, _ST = (
    vocab.AXIS_COLOR,
    vocab.AXIS_PRINT,
    vocab.AXIS_FIT,
    vocab.AXIS_SILHOUETTE,
    vocab.AXIS_LENGTH,
    vocab.AXIS_MATERIAL,
    vocab.AXIS_STYLE,
)
_COUNTRIES: Final = ("GB", "DE", "FR", "IT", "ES")

# (категория, база, [(ось, значение, фраза, GB, DE, FR, IT, ES), …])
_Row = tuple[str, str, str, str, str, str, str, str]
# Таблица данных: строка = пара и пять переводов, форматтер её не перекладывает.
# fmt: off
_GROUPS: Final[list[tuple[str | None, str | None, list[_Row]]]] = [
    (
        "TOPS_SWEATERS",
        "свитер",
        [
            (_C, "RED", "бордовый свитер", "burgundy jumper", "bordeaux pullover", "pull bordeaux", "maglione bordeaux", "jersey burdeos"),
            (_C, "BROWN", "коричневый свитер", "brown jumper", "brauner pullover", "pull marron", "maglione marrone", "jersey marrón"),
            (_C, "BEIGE", "бежевый свитер", "beige jumper", "beiger pullover", "pull beige", "maglione beige", "jersey beige"),
            (_C, "GREY", "серый свитер", "grey jumper", "grauer pullover", "pull gris", "maglione grigio", "jersey gris"),
            (_C, "BLUE", "синий свитер", "blue jumper", "blauer pullover", "pull bleu", "maglione blu", "jersey azul"),
            (_C, "PURPLE", "фиолетовый свитер", "purple jumper", "lila pullover", "pull violet", "maglione viola", "jersey morado"),
            (_C, "GREEN", "зеленый свитер", "green jumper", "grüner pullover", "pull vert", "maglione verde", "jersey verde"),
            (_C, "WHITE", "белый свитер", "white jumper", "weißer pullover", "pull blanc", "maglione bianco", "jersey blanco"),
            (_C, "BLACK", "черный свитер", "black jumper", "schwarzer pullover", "pull noir", "maglione nero", "jersey negro"),
            (_C, "PINK", "розовый свитер", "pink jumper", "rosa pullover", "pull rose", "maglione rosa", "jersey rosa"),
            (_C, "LIGHT_BLUE", "голубой свитер", "light blue jumper", "hellblauer pullover", "pull bleu ciel", "maglione azzurro", "jersey azul claro"),
            (_C, "RED", "красный свитер", "red jumper", "roter pullover", "pull rouge", "maglione rosso", "jersey rojo"),
            (_F, "OVERSIZE", "свитер оверсайз", "oversized jumper", "oversize pullover", "pull oversize", "maglione oversize", "jersey oversize"),
            (_L, "CROPPED", "укороченный свитер", "cropped jumper", "kurzer pullover", "pull court", "maglione corto", "jersey corto"),
            (_P, "STRIPES", "свитер в полоску", "striped jumper", "gestreifter pullover", "pull rayé", "maglione a righe", "jersey de rayas"),
        ],
    ),
    (
        "TOPS_SWEATERS",
        "кардиган",
        [
            (_C, "BEIGE", "бежевый кардиган", "beige cardigan", "beige strickjacke", "gilet femme beige", "cardigan beige", "cárdigan beige"),
            (_C, "GREY", "серый кардиган", "grey cardigan", "graue strickjacke", "gilet femme gris", "cardigan grigio", "cárdigan gris"),
            (_C, "RED", "бордовый кардиган", "burgundy cardigan", "bordeaux strickjacke", "gilet femme bordeaux", "cardigan bordeaux", "cárdigan burdeos"),
            (_F, "OVERSIZE", "кардиган оверсайз", "oversized cardigan", "oversize strickjacke", "gilet oversize femme", "cardigan oversize", "cárdigan oversize"),
            (_L, "CROPPED", "укороченный кардиган", "cropped cardigan", "kurze strickjacke", "gilet court femme", "cardigan corto", "cárdigan corto"),
            (_L, "LONG", "длинный кардиган", "long cardigan", "lange strickjacke", "gilet long femme", "cardigan lungo", "cárdigan largo"),
        ],
    ),
    (
        "TOPS_SHIRTS",
        "блузка",
        [
            (_M, "SATIN", "атласная блузка", "satin blouse", "satin bluse", "chemisier satin", "camicetta in raso", "blusa satinada"),
            (_M, "LACE", "кружевная блузка", "lace blouse", "spitzenbluse", "chemisier dentelle", "camicetta in pizzo", "blusa de encaje"),
            (_C, "WHITE", "белая блузка", "white blouse", "weiße bluse", "chemisier blanc", "camicetta bianca", "blusa blanca"),
            (_C, "RED", "бордовая блузка", "burgundy blouse", "bordeaux bluse", "chemisier bordeaux", "camicetta bordeaux", "blusa burdeos"),
            (_C, "BLUE", "синяя блузка", "blue blouse", "blaue bluse", "chemisier bleu", "camicetta blu", "blusa azul"),
            (_P, "FLORAL", "блузка в цветочек", "floral blouse", "geblümte bluse", "chemisier fleuri", "camicetta a fiori", "blusa de flores"),
            (_P, "POLKA_DOT", "блузка в горошек", "polka dot blouse", "gepunktete bluse", "chemisier à pois", "camicetta a pois", "blusa de lunares"),
        ],
    ),
    (
        "TOPS_SHIRTS",
        "рубашка женская",
        [
            (_P, "STRIPES", "рубашка женская в полоску", "womens striped shirt", "gestreifte hemdbluse damen", "chemise rayée femme", "camicia a righe donna", "camisa de rayas mujer"),
            (_F, "OVERSIZE", "рубашка женская оверсайз", "womens oversized shirt", "oversize hemdbluse damen", "chemise oversize femme", "camicia oversize donna", "camisa oversize mujer"),
            (_C, "WHITE", "белая рубашка женская", "womens white shirt", "weiße hemdbluse damen", "chemise blanche femme", "camicia bianca donna", "camisa blanca mujer"),
            (_M, "DENIM", "джинсовая рубашка женская", "womens denim shirt", "jeanshemd damen", "chemise en jean femme", "camicia di jeans donna", "camisa vaquera mujer"),
            (_C, "LIGHT_BLUE", "голубая рубашка женская", "womens light blue shirt", "hellblaue hemdbluse damen", "chemise bleu ciel femme", "camicia azzurra donna", "camisa azul claro mujer"),
        ],
    ),
    (
        "TOPS_HOODIES",
        "худи женское",
        [
            (_F, "OVERSIZE", "худи оверсайз женское", "womens oversized hoodie", "oversize hoodie damen", "sweat à capuche oversize femme", "felpa oversize donna", "sudadera oversize mujer"),
            (_C, "GREY", "серое худи женское", "womens grey hoodie", "graue hoodie damen", "sweat à capuche gris femme", "felpa grigia donna", "sudadera gris mujer"),
        ],
    ),
    (
        "BOTTOMS_SKIRTS",
        "юбка",
        [
            (_L, "MIDI", "юбка миди", "midi skirt", "midirock", "jupe midi", "gonna midi", "falda midi"),
            (_L, "MAXI", "юбка макси", "maxi skirt", "maxirock", "jupe longue", "gonna lunga", "falda larga"),
            (_L, "SHORT", "юбка мини", "mini skirt", "minirock", "mini jupe", "minigonna", "minifalda"),
            (_M, "SATIN", "атласная юбка", "satin skirt", "satinrock", "jupe satin", "gonna in raso", "falda satinada"),
            (_M, "LEATHER", "кожаная юбка", "leather skirt", "lederrock", "jupe en cuir", "gonna in pelle", "falda de cuero"),
            (_M, "SUEDE", "замшевая юбка", "suede skirt", "wildlederrock", "jupe en daim", "gonna scamosciata", "falda de ante"),
            (_M, "DENIM", "джинсовая юбка", "denim skirt", "jeansrock", "jupe en jean", "gonna di jeans", "falda vaquera"),
            (_M, "KNIT", "трикотажная юбка", "knitted skirt", "strickrock", "jupe en maille", "gonna in maglia", "falda de punto"),
            (_P, "CHECK", "юбка в клетку", "checked skirt", "karierter rock", "jupe à carreaux", "gonna a quadri", "falda de cuadros"),
            (_P, "ANIMAL", "леопардовая юбка", "leopard skirt", "leoparden rock", "jupe léopard", "gonna leopardata", "falda de leopardo"),
            (_P, "FLORAL", "юбка в цветочек", "floral skirt", "geblümter rock", "jupe fleurie", "gonna a fiori", "falda de flores"),
            (_P, "POLKA_DOT", "юбка в горошек", "polka dot skirt", "gepunkteter rock", "jupe à pois", "gonna a pois", "falda de lunares"),
            (_S, "PENCIL", "юбка карандаш", "pencil skirt", "bleistiftrock", "jupe crayon", "gonna a tubino", "falda lápiz"),
            (_S, "A_LINE", "юбка трапеция", "a line skirt", "a linien rock", "jupe trapèze", "gonna svasata", "falda evasé"),
            (_S, "PUFFY", "юбка баллон", "puffball skirt", "ballonrock", "jupe boule", "gonna a palloncino", "falda globo"),
            (_S, "FLARE", "юбка солнце", "flared skirt", "glockenrock", "jupe évasée", "gonna a ruota", "falda de vuelo"),
            (_C, "RED", "бордовая юбка", "burgundy skirt", "bordeaux rock", "jupe bordeaux", "gonna bordeaux", "falda burdeos"),
            (_C, "BROWN", "коричневая юбка", "brown skirt", "brauner rock", "jupe marron", "gonna marrone", "falda marrón"),
            (_C, "BLACK", "черная юбка", "black skirt", "schwarzer rock", "jupe noire", "gonna nera", "falda negra"),
            (_C, "GREY", "серая юбка", "grey skirt", "grauer rock", "jupe grise", "gonna grigia", "falda gris"),
            (_C, "BEIGE", "бежевая юбка", "beige skirt", "beiger rock", "jupe beige", "gonna beige", "falda beige"),
        ],
    ),
    (
        "BOTTOMS_JEANS",
        "джинсы женские",
        [
            (_S, "WIDE", "широкие джинсы женские", "womens wide leg jeans", "weite jeans damen", "jean large femme", "jeans a gamba larga donna", "vaqueros anchos mujer"),
            (_S, "FLARE", "джинсы клеш женские", "womens flared jeans", "schlagjeans damen", "jean évasé femme", "jeans a zampa donna", "vaqueros acampanados mujer"),
            (_S, "SKINNY", "джинсы скинни женские", "womens skinny jeans", "skinny jeans damen", "jean skinny femme", "jeans skinny donna", "vaqueros pitillo mujer"),
            (_S, "STRAIGHT", "прямые джинсы женские", "womens straight jeans", "gerade jeans damen", "jean droit femme", "jeans dritti donna", "vaqueros rectos mujer"),
            (_S, "MOM", "джинсы мом женские", "womens mom jeans", "mom jeans damen", "mom jean femme", "mom jeans donna", "mom jeans mujer"),
            (_S, "PUFFY", "джинсы баллон женские", "womens barrel jeans", "barrel jeans damen", "jean barrel femme", "jeans barrel donna", "vaqueros barrel mujer"),
            (_F, "LOOSE", "джинсы багги женские", "womens baggy jeans", "baggy jeans damen", "jean baggy femme", "jeans baggy donna", "vaqueros baggy mujer"),
            (_L, "CROPPED", "укороченные джинсы женские", "womens cropped jeans", "cropped jeans damen", "jean court femme", "jeans corti donna", "vaqueros tobilleros mujer"),
            (_C, "WHITE", "белые джинсы женские", "womens white jeans", "weiße jeans damen", "jean blanc femme", "jeans bianchi donna", "vaqueros blancos mujer"),
            (_C, "BLACK", "черные джинсы женские", "womens black jeans", "schwarze jeans damen", "jean noir femme", "jeans neri donna", "vaqueros negros mujer"),
            (_C, "GREY", "серые джинсы женские", "womens grey jeans", "graue jeans damen", "jean gris femme", "jeans grigi donna", "vaqueros grises mujer"),
            (_C, "LIGHT_BLUE", "голубые джинсы женские", "womens light blue jeans", "hellblaue jeans damen", "jean bleu clair femme", "jeans chiari donna", "vaqueros azul claro mujer"),
        ],
    ),
    (
        "BOTTOMS_PANTS",
        "брюки женские",
        [
            (_S, "WIDE", "широкие брюки женские", "womens wide leg trousers", "weite hose damen", "pantalon large femme", "pantaloni larghi donna", "pantalones anchos mujer"),
            (_S, "FLARE", "брюки клеш женские", "womens flared trousers", "schlaghose damen", "pantalon évasé femme", "pantaloni a zampa donna", "pantalones acampanados mujer"),
            (_S, "STRAIGHT", "прямые брюки женские", "womens straight trousers", "gerade hose damen", "pantalon droit femme", "pantaloni dritti donna", "pantalones rectos mujer"),
            (_S, "SKINNY", "узкие брюки женские", "womens skinny trousers", "enge hose damen", "pantalon slim femme", "pantaloni skinny donna", "pantalones pitillo mujer"),
            (_M, "LEATHER", "кожаные брюки женские", "womens leather trousers", "lederhose damen", "pantalon en cuir femme", "pantaloni in pelle donna", "pantalones de cuero mujer"),
            (_M, "SATIN", "атласные брюки женские", "womens satin trousers", "satinhose damen", "pantalon satin femme", "pantaloni in raso donna", "pantalones satinados mujer"),
            (_M, "KNIT", "трикотажные брюки женские", "womens knitted trousers", "strickhose damen", "pantalon en maille femme", "pantaloni in maglia donna", "pantalones de punto mujer"),
            (_P, "CHECK", "брюки в клетку женские", "womens check trousers", "karierte hose damen", "pantalon à carreaux femme", "pantaloni a quadri donna", "pantalones de cuadros mujer"),
            (_P, "STRIPES", "брюки в полоску женские", "womens pinstripe trousers", "nadelstreifenhose damen", "pantalon rayé femme", "pantaloni gessati donna", "pantalones de rayas mujer"),
            (_C, "BROWN", "коричневые брюки женские", "womens brown trousers", "braune hose damen", "pantalon marron femme", "pantaloni marroni donna", "pantalones marrones mujer"),
            (_C, "BEIGE", "бежевые брюки женские", "womens beige trousers", "beige hose damen", "pantalon beige femme", "pantaloni beige donna", "pantalones beige mujer"),
            (_C, "GREY", "серые брюки женские", "womens grey trousers", "graue hose damen", "pantalon gris femme", "pantaloni grigi donna", "pantalones grises mujer"),
            (_C, "BLACK", "черные брюки женские", "womens black trousers", "schwarze hose damen", "pantalon noir femme", "pantaloni neri donna", "pantalones negros mujer"),
            (_C, "RED", "бордовые брюки женские", "womens burgundy trousers", "bordeaux hose damen", "pantalon bordeaux femme", "pantaloni bordeaux donna", "pantalones burdeos mujer"),
        ],
    ),
    (
        "DRESSES_DRESSES",
        "платье",
        [
            (_L, "MIDI", "платье миди", "midi dress", "midikleid", "robe midi", "vestito midi", "vestido midi"),
            (_L, "MAXI", "платье макси", "maxi dress", "maxikleid", "robe longue", "vestito lungo", "vestido largo"),
            (_L, "SHORT", "платье мини", "mini dress", "minikleid", "robe courte", "minivestito", "vestido corto"),
            (_M, "SATIN", "атласное платье", "satin dress", "satinkleid", "robe en satin", "vestito in raso", "vestido satinado"),
            (_M, "KNIT", "трикотажное платье", "knitted dress", "strickkleid", "robe en maille", "abito in maglia", "vestido de punto"),
            (_M, "LACE", "кружевное платье", "lace dress", "spitzenkleid", "robe en dentelle", "vestito in pizzo", "vestido de encaje"),
            (_M, "LEATHER", "кожаное платье", "leather dress", "lederkleid", "robe en cuir", "vestito in pelle", "vestido de cuero"),
            (_M, "DENIM", "джинсовое платье", "denim dress", "jeanskleid", "robe en jean", "vestito di jeans", "vestido vaquero"),
            (_P, "FLORAL", "платье в цветочек", "floral dress", "geblümtes kleid", "robe fleurie", "vestito a fiori", "vestido de flores"),
            (_P, "POLKA_DOT", "платье в горошек", "polka dot dress", "gepunktetes kleid", "robe à pois", "vestito a pois", "vestido de lunares"),
            (_P, "ANIMAL", "леопардовое платье", "leopard dress", "leopardenkleid", "robe léopard", "vestito leopardato", "vestido de leopardo"),
            (_P, "CHECK", "платье в клетку", "checked dress", "kariertes kleid", "robe à carreaux", "vestito a quadri", "vestido de cuadros"),
            (_P, "STRIPES", "платье в полоску", "striped dress", "gestreiftes kleid", "robe rayée", "vestito a righe", "vestido de rayas"),
            (_S, "A_LINE", "платье трапеция", "a line dress", "a linien kleid", "robe trapèze", "vestito svasato", "vestido evasé"),
            (_S, "PENCIL", "платье футляр", "pencil dress", "etuikleid", "robe fourreau", "tubino", "vestido tubo"),
            (_F, "SLIM", "приталенное платье", "fitted dress", "tailliertes kleid", "robe cintrée", "vestito aderente", "vestido entallado"),
            (_F, "OVERSIZE", "платье оверсайз", "oversized dress", "oversize kleid", "robe oversize", "vestito oversize", "vestido oversize"),
            (_C, "RED", "бордовое платье", "burgundy dress", "bordeaux kleid", "robe bordeaux", "vestito bordeaux", "vestido burdeos"),
            (_C, "BROWN", "коричневое платье", "brown dress", "braunes kleid", "robe marron", "vestito marrone", "vestido marrón"),
            (_C, "BLUE", "синее платье", "blue dress", "blaues kleid", "robe bleue", "vestito blu", "vestido azul"),
            (_C, "PURPLE", "фиолетовое платье", "purple dress", "lila kleid", "robe violette", "vestito viola", "vestido morado"),
            (_C, "GREEN", "зеленое платье", "green dress", "grünes kleid", "robe verte", "vestito verde", "vestido verde"),
            (_C, "BLACK", "черное платье", "black dress", "schwarzes kleid", "robe noire", "vestito nero", "vestido negro"),
            (_C, "WHITE", "белое платье", "white dress", "weißes kleid", "robe blanche", "vestito bianco", "vestido blanco"),
            (_C, "PINK", "розовое платье", "pink dress", "rosa kleid", "robe rose", "vestito rosa", "vestido rosa"),
            (_C, "RED", "красное платье", "red dress", "rotes kleid", "robe rouge", "vestito rosso", "vestido rojo"),
        ],
    ),
    (
        "OUTERWEAR_COATS",
        "пальто",
        [
            (_C, "RED", "бордовое пальто", "burgundy coat", "bordeaux mantel", "manteau bordeaux", "cappotto bordeaux", "abrigo burdeos"),
            (_C, "BROWN", "коричневое пальто", "brown coat", "brauner mantel", "manteau marron", "cappotto marrone", "abrigo marrón"),
            (_C, "BEIGE", "бежевое пальто", "camel coat", "camel mantel", "manteau camel", "cappotto cammello", "abrigo camel"),
            (_C, "GREY", "серое пальто", "grey coat", "grauer mantel", "manteau gris", "cappotto grigio", "abrigo gris"),
            (_C, "BLACK", "черное пальто", "black coat", "schwarzer mantel", "manteau noir", "cappotto nero", "abrigo negro"),
            (_C, "BLUE", "синее пальто", "navy coat", "dunkelblauer mantel", "manteau bleu marine", "cappotto blu", "abrigo azul marino"),
            (_C, "GREEN", "зеленое пальто", "green coat", "grüner mantel", "manteau vert", "cappotto verde", "abrigo verde"),
            (_F, "OVERSIZE", "пальто оверсайз", "oversized coat", "oversize mantel", "manteau oversize", "cappotto oversize", "abrigo oversize"),
            (_F, "SLIM", "приталенное пальто", "fitted coat", "taillierter mantel", "manteau cintré", "cappotto sciancrato", "abrigo entallado"),
            (_L, "LONG", "длинное пальто", "long coat", "langer mantel", "manteau long", "cappotto lungo", "abrigo largo"),
            (_L, "SHORT", "короткое пальто", "short coat", "kurzer mantel", "manteau court", "cappotto corto", "abrigo corto"),
            (_P, "CHECK", "пальто в клетку", "check coat", "karierter mantel", "manteau à carreaux", "cappotto a quadri", "abrigo de cuadros"),
            (_M, "FUR", "пальто с меховым воротником", "coat with fur collar", "mantel mit fellkragen", "manteau col fourrure", "cappotto con collo di pelliccia", "abrigo con cuello de pelo"),
            (_M, "LEATHER", "кожаное пальто", "leather coat", "ledermantel", "manteau en cuir", "cappotto di pelle", "abrigo de cuero"),
            (_M, "SUEDE", "замшевое пальто", "suede coat", "wildledermantel", "manteau en daim", "cappotto scamosciato", "abrigo de ante"),
        ],
    ),
    (
        "OUTERWEAR_RAINCOATS",
        "тренч",
        [
            (_C, "BEIGE", "бежевый тренч", "beige trench coat", "beiger trenchcoat", "trench beige", "trench beige", "gabardina beige"),
            (_C, "BLACK", "черный тренч", "black trench coat", "schwarzer trenchcoat", "trench noir", "trench nero", "gabardina negra"),
            (_L, "LONG", "длинный тренч", "long trench coat", "langer trenchcoat", "trench long", "trench lungo", "gabardina larga"),
            (_M, "LEATHER", "кожаный тренч", "leather trench coat", "leder trenchcoat", "trench en cuir", "trench in pelle", "gabardina de cuero"),
        ],
    ),
    (
        "OUTERWEAR_JACKETS",
        "куртка женская",
        [
            (_M, "LEATHER", "кожаная куртка женская", "womens leather jacket", "lederjacke damen", "veste en cuir femme", "giacca di pelle donna", "chaqueta de cuero mujer"),
            (_M, "SUEDE", "замшевая куртка женская", "womens suede jacket", "wildlederjacke damen", "veste en daim femme", "giacca scamosciata donna", "chaqueta de ante mujer"),
            (_M, "DENIM", "джинсовая куртка женская", "womens denim jacket", "jeansjacke damen", "veste en jean femme", "giacca di jeans donna", "chaqueta vaquera mujer"),
            (_M, "QUILTED", "стеганая куртка женская", "womens quilted jacket", "steppjacke damen", "veste matelassée femme", "giacca trapuntata donna", "chaqueta acolchada mujer"),
            (_M, "FUR", "дубленка женская", "womens shearling jacket", "lammfelljacke damen", "veste en peau lainée femme", "giacca shearling donna", "chaqueta de borrego mujer"),
            (_L, "CROPPED", "укороченная куртка женская", "womens cropped jacket", "kurze jacke damen", "veste courte femme", "giacca corta donna", "chaqueta corta mujer"),
            (_C, "BROWN", "коричневая куртка женская", "womens brown jacket", "braune jacke damen", "veste marron femme", "giacca marrone donna", "chaqueta marrón mujer"),
            (_C, "RED", "бордовая куртка женская", "womens burgundy jacket", "bordeaux jacke damen", "veste bordeaux femme", "giacca bordeaux donna", "chaqueta burdeos mujer"),
            (_F, "OVERSIZE", "куртка оверсайз женская", "womens oversized jacket", "oversize jacke damen", "veste oversize femme", "giacca oversize donna", "chaqueta oversize mujer"),
        ],
    ),
    (
        "OUTERWEAR_PUFFERS",
        "пуховик",
        [
            (_L, "LONG", "длинный пуховик", "long puffer coat", "lange daunenjacke", "doudoune longue", "piumino lungo", "plumífero largo"),
            (_L, "CROPPED", "короткий пуховик", "cropped puffer jacket", "kurze daunenjacke", "doudoune courte", "piumino corto", "plumífero corto"),
            (_C, "BEIGE", "бежевый пуховик", "beige puffer jacket", "beige daunenjacke", "doudoune beige", "piumino beige", "plumífero beige"),
            (_C, "BLACK", "черный пуховик", "black puffer jacket", "schwarze daunenjacke", "doudoune noire", "piumino nero", "plumífero negro"),
            (_F, "OVERSIZE", "пуховик оверсайз", "oversized puffer jacket", "oversize daunenjacke", "doudoune oversize", "piumino oversize", "plumífero oversize"),
        ],
    ),
    (
        "OUTERWEAR_BLAZERS",
        "жакет женский",
        [
            (_F, "OVERSIZE", "жакет оверсайз женский", "womens oversized blazer", "oversize blazer damen", "blazer oversize femme", "blazer oversize donna", "blazer oversize mujer"),
            (_F, "SLIM", "приталенный жакет женский", "womens fitted blazer", "taillierter blazer damen", "blazer cintré femme", "blazer sciancrato donna", "blazer entallado mujer"),
            (_P, "CHECK", "жакет в клетку женский", "womens check blazer", "karierter blazer damen", "blazer à carreaux femme", "blazer a quadri donna", "blazer de cuadros mujer"),
            (_C, "BROWN", "коричневый жакет женский", "womens brown blazer", "brauner blazer damen", "blazer marron femme", "blazer marrone donna", "blazer marrón mujer"),
            (_C, "BEIGE", "бежевый жакет женский", "womens beige blazer", "beiger blazer damen", "blazer beige femme", "blazer beige donna", "blazer beige mujer"),
            (_C, "GREY", "серый жакет женский", "womens grey blazer", "grauer blazer damen", "blazer gris femme", "blazer grigio donna", "blazer gris mujer"),
            (_M, "LEATHER", "кожаный жакет женский", "womens leather blazer", "leder blazer damen", "blazer en cuir femme", "blazer in pelle donna", "blazer de cuero mujer"),
            (_M, "SUEDE", "замшевый жакет женский", "womens suede blazer", "wildleder blazer damen", "blazer en daim femme", "blazer scamosciato donna", "blazer de ante mujer"),
        ],
    ),
    (
        "FOOTWEAR_BOOTS",
        "сапоги женские",
        [
            (_M, "SUEDE", "сапоги замшевые женские", "womens suede boots", "wildlederstiefel damen", "bottes en daim femme", "stivali scamosciati donna", "botas de ante mujer"),
            (_M, "LEATHER", "кожаные сапоги женские", "womens leather boots", "lederstiefel damen", "bottes en cuir femme", "stivali in pelle donna", "botas de cuero mujer"),
            (_C, "BROWN", "коричневые сапоги женские", "womens brown boots", "braune stiefel damen", "bottes marron femme", "stivali marroni donna", "botas marrones mujer"),
            (_C, "RED", "бордовые сапоги женские", "womens burgundy boots", "bordeaux stiefel damen", "bottes bordeaux femme", "stivali bordeaux donna", "botas burdeos mujer"),
            (_C, "WHITE", "белые сапоги женские", "womens white boots", "weiße stiefel damen", "bottes blanches femme", "stivali bianchi donna", "botas blancas mujer"),
        ],
    ),
    (
        "FOOTWEAR_BOOTS",
        "ботинки женские",
        [
            (_P, "ANIMAL", "леопардовые ботинки женские", "womens leopard ankle boots", "leoparden stiefeletten damen", "bottines léopard femme", "stivaletti leopardati donna", "botines de leopardo mujer"),
            (_M, "SUEDE", "замшевые ботинки женские", "womens suede ankle boots", "wildleder stiefeletten damen", "bottines en daim femme", "stivaletti scamosciati donna", "botines de ante mujer"),
            (_C, "BLACK", "черные ботинки женские", "womens black ankle boots", "schwarze stiefeletten damen", "bottines noires femme", "stivaletti neri donna", "botines negros mujer"),
            (_C, "BROWN", "коричневые ботинки женские", "womens brown ankle boots", "braune stiefeletten damen", "bottines marron femme", "stivaletti marroni donna", "botines marrones mujer"),
        ],
    ),
    (
        "FOOTWEAR_SNEAKERS",
        "кроссовки женские",
        [
            (_C, "WHITE", "белые кроссовки женские", "womens white trainers", "weiße sneaker damen", "baskets blanches femme", "sneakers bianche donna", "zapatillas blancas mujer"),
            (_C, "GREY", "серые кроссовки женские", "womens grey trainers", "graue sneaker damen", "baskets grises femme", "sneakers grigie donna", "zapatillas grises mujer"),
            (_M, "SUEDE", "замшевые кроссовки женские", "womens suede trainers", "wildleder sneaker damen", "baskets en daim femme", "sneakers scamosciate donna", "zapatillas de ante mujer"),
        ],
    ),
    (
        "FOOTWEAR_SHOES",
        "лоферы женские",
        [
            (_C, "BROWN", "коричневые лоферы женские", "womens brown loafers", "braune loafer damen", "mocassins marron femme", "mocassini marroni donna", "mocasines marrones mujer"),
            (_C, "BLACK", "черные лоферы женские", "womens black loafers", "schwarze loafer damen", "mocassins noirs femme", "mocassini neri donna", "mocasines negros mujer"),
            (_M, "SUEDE", "замшевые лоферы женские", "womens suede loafers", "wildleder loafer damen", "mocassins en daim femme", "mocassini scamosciati donna", "mocasines de ante mujer"),
        ],
    ),
    (
        None,
        None,
        [
            (_ST, "CLASSIC", "олд мани стиль", "old money style", "old money stil", "style old money", "stile old money", "estilo old money"),
            (_ST, "SPORTY", "спорт шик", "sporty chic", "sporty chic stil", "style sport chic", "stile sporty chic", "estilo sport chic"),
            (_ST, "ROMANTIC", "романтичный стиль одежды", "romantic style outfit", "romantischer kleidungsstil", "style romantique", "stile romantico", "estilo romántico"),
            (_ST, "MINIMAL", "минимализм в одежде", "minimalist outfit", "minimalistischer stil", "style minimaliste", "stile minimal", "estilo minimalista"),
            (_ST, "CASUAL", "стиль кэжуал", "casual outfit", "casual outfit damen", "tenue décontractée", "outfit casual", "outfit casual mujer"),
            (_ST, "BOLD", "максимализм в одежде", "maximalist fashion", "maximalismus mode", "maximalisme mode", "massimalismo moda", "maximalismo moda"),
        ],
    ),
]
# fmt: on


def phrases_v1() -> list[dict[str, object]]:
    """Строки сида в форме таблицы `fashion_phrases`."""
    out: list[dict[str, object]] = []
    for category_key, baseline, rows in _GROUPS:
        for axis, value, phrase, *glob in rows:
            out.append(
                {
                    "axis": axis,
                    "value": value,
                    "category_key": category_key,
                    "phrase_ru": phrase,
                    "baseline_ru": baseline,
                    "phrases_global": dict(zip(_COUNTRIES, glob, strict=True)),
                    "enabled": True,
                }
            )
    return out


async def seed_phrases(session: AsyncSession) -> int:
    """Вставить недостающие фразы v1; правки и выключения CRM не трогает. Возвращает число строк
    сида (как `seed_categories`)."""
    rows = phrases_v1()
    await session.execute(
        pg_insert(FashionPhrase)
        .values(rows)
        .on_conflict_do_nothing(index_elements=[FashionPhrase.phrase_ru])
    )
    return len(rows)
