# Upscaling dei video SD a 720p: valutazione

Riguarda i titoli della lista `data/lista_SD.xlsx` per cui non esiste una versione migliore (stato "Non esiste: valutare upscaling").

## Premessa: cosa può fare l'upscaling e cosa no

- **Il dettaglio che manca non si recupera.** Un modello di intelligenza artificiale (IA) *inventa* dettaglio plausibile: con l'animazione (linee nette, colori piatti) il risultato è spesso ottimo; con il "live action" (volti, pelle, grana) può dare un effetto plastificato o artefatti.
- **La TV fa già un upscaling.** Una TV 4K porta ogni SD a 4K in tempo reale con il suo processore. Un upscaling IA a 720p conviene solo se è visibilmente migliore di quello della TV, cosa che accade quasi sempre con gli anime e meno con i film o le serie dal vero.
- **Il file cresce.** Un 720p HEVC pesa circa il 60–120% in più dello stesso video SD in HEVC. Va contro l'obiettivo del risparmio di spazio: conviene farlo solo dove il guadagno visivo si vede.
- **Prima la pulizia, poi l'ingrandimento.** Le sorgenti DVD vanno deinterlacciate bene (QTGMC) e i vecchi DivX vanno ripuliti dai blocchi di compressione, altrimenti l'IA ingrandisce anche i difetti.

## Strumenti open source adatti a un PC con GPU NVIDIA

| Strumento | Licenza | Ideale per | Note |
|---|---|---|---|
| **Video2X** (v6) | AGPL-3.0 | Uso semplice, a lotti | Interfaccia grafica e riga di comando per Windows. Integra Real-ESRGAN, Real-CUGAN, Anime4K e RIFE. Usa la GPU tramite Vulkan (ncnn). È il modo più rapido per partire |
| **Real-ESRGAN** (`realesr-animevideov3`) | BSD-3 | Anime e cartoni | Modello leggero, pensato per il video e coerente tra un fotogramma e l'altro. Tende a "lisciare" un po' |
| **Real-CUGAN** | MIT | Anime | Linee molto pulite; ha livelli di riduzione del rumore regolabili |
| **Anime4K** | MIT | Anime, risultato prudente | Sono shader: molto veloci, effetto leggero e fedele |
| **VapourSynth + vs-mlrt** (TensorRT) | LGPL / GPL | Massima qualità e velocità | Esegue gli stessi modelli con TensorRT sulla GPU NVIDIA (molto più veloce di Vulkan). Permette anche il deinterlacciamento QTGMC e la pulizia dai blocchi nella stessa catena. Configurazione più tecnica, ma si integra bene nello script di conversione |
| Real-ESRGAN `general-x4v3` | BSD-3 | Live action | È il "meno peggio" per il dal vero. Va provato su pochi file prima di usarlo |

Escluso: Topaz Video AI (molto valido sul live action, ma commerciale).

## Proposta

1. **Anime e cartoni SD** (la maggior parte dei titoli SD): upscaling a 720p con Real-CUGAN o Real-ESRGAN animevideov3. Per i 4:3 la risoluzione finale è 960×720, così non si deformano le proporzioni.
2. **Serie e film dal vero SD:** di default **non** ingrandire. Ricodificarli in HEVC mantenendo la risoluzione e lasciare l'upscaling alla TV. Fare un'eccezione solo dove una prova mostra un miglioramento chiaro.
3. **Catena unica nello strumento finale:** VapourSynth (deinterlacciamento, pulizia, upscaling su GPU) → `hevc_nvenc` 10 bit → MKV. Tutto sulla GPU, con la CPU libera.
4. **Prova prima di decidere:** a test di codifica conclusi, si confrontano fianco a fianco 3 o 4 file SD del campione (anime, cartone occidentale, serie dal vero), con i vari modelli e con l'upscaling della TV.

La velocità reale va misurata nella prova. Indicativamente, i modelli leggeri per anime con TensorRT lavorano a più fotogrammi al secondo di quanti ne abbia il video, quindi più veloci del tempo reale; i modelli pesanti come Real-CUGAN sono più lenti del tempo reale.
