# Como revisar livros novos

Roteiro para deixar qualquer livro no padrão da biblioteca. Serve para o Claude e para uso manual.
Ferramenta: `python3 livros/revisar.py -h`.

Livros novos passam antes pela revisão automática (`livros/auto.py`, ver [`README.md`](README.md)). Este roteiro é para o que ela não resolve: coletânea, capítulo repetido, livro sem parágrafos ou leitura mais cuidadosa.

## Padrão da biblioteca

- **Falas** com travessão: `— Vamos — disse Pedro. — Já é tarde.` Aspas só para citação, ironia e pensamento.
- **Capítulos**: cada um no índice do Kindle e na página "Sumário", como `Capítulo 3 — Título` (ou narrador). Nárnia usa `3. Título`.
- **Sem propaganda** de site. Ficam a folha de rosto, os créditos, o tradutor e a dedicatória do livro.
- **Metadados**: título limpo, autor, série e número, idioma `por` e sinopse. Editora e ISBN só se o próprio livro informar; nunca o nome do site.
- **Categorias**: `Fantasia, Infantojuvenil` (Harry Potter, Nárnia) ou `Fantasia, Jovem adulto` (House of Night), `Fantasia` (Tolkien), `Policial, Clássico` (Sherlock Holmes).
- Formato EPUB (o Send to Kindle não aceita MOBI).

## Passo a passo

1. **Backup**: copiar `projects/calibre/data/library` para `~/backups/calibre-antes-<motivo>-<data>/`.
2. **Copiar** o EPUB para uma pasta temporária. Nunca editar direto na biblioteca.
3. **Checar**: `revisar.py checar livro.epub`. Mostra falas, índice, palavras partidas, hífens perdidos, frases coladas, HTML inválido e propaganda.
4. **Ler os candidatos** e montar `trocas.json` só com os erros reais: `[["lín gua", "língua"]]`. Muitos avisos são falsos ("percorri a" não é "percorria").
5. **Corrigir**: `revisar.py corrigir livro.epub limpo.epub --trocas trocas.json`
   - `--aspas` se as falas vierem entre “aspas”.
   - `--colados` se as falas vierem como `—Oi,— disse Fulano.` (travessão grudado).
   - `--juntar` se houver parágrafos cortados no meio. Conferir poemas, cartas e listas depois.
6. **Comparar**: `revisar.py comparar livro.epub limpo.epub`. Deve dar IDÊNTICO; qualquer diferença precisa ter explicação (acento corrigido, por exemplo).
7. **Padronizar**: `revisar.py padronizar limpo.epub final.epub`. Conferir a lista de capítulos que ele imprime.
8. **Ler uma amostra** de 30 a 50 falas e as primeiras páginas. Conferir se há capítulo repetido ou faltando (comparar o texto dos capítulos, não só os títulos).
   Rodar `checar` de novo no arquivo final: não pode restar travessão colado nem site na editora. A lista mostra só até 8 exemplos por tipo; o número ao lado é o total.
9. **Testar** a conversão: `ebook-convert final.epub teste.azw3` no contêiner do Calibre.
10. **Aplicar** (abaixo) e conferir contagem de livros, metadados e site.
11. **Avisar** quais livros precisam ser apagados do Kindle e reenviados: a cópia antiga não se atualiza.

EPUB vindo de PDF pode não ter parágrafos, capítulos nem travessões. Nesse caso é preciso reconstruir o livro; a ferramenta sozinha não resolve.

## Coletânea em um arquivo só

Dividir pelos volumes marcados no próprio arquivo. Usar a capa e o ISBN de cada volume que vierem dentro dele, repetir a página de créditos em todos e montar índice em níveis (obra, parte, capítulo). Conferir que os volumes somados têm o mesmo texto do original.

## Texto com muitas palavras partidas

Unir por vocabulário (juntar "joga va" quando "jogava" existe na biblioteca e um dos pedaços não) e **ler a lista inteira** antes de aceitar. Erros já vistos: "de tê-lo" virando "detê-lo", "Já" virando "Jà", "ver-se-á" virando "ver-se-à", "verde - escuro" virando "verde — escuro".

## Aplicar na biblioteca

Só com o site parado e `data/ingest` vazia. Em `projects/calibre`, com `final` = pasta contendo `ID.epub` e `aplica.sh`:

```bash
docker compose stop
docker run --rm -m 1g -u 1000:1000 -e HOME=/tmp -e LANG=C.UTF-8 \
  -v $PWD/data/library:/biblioteca -v /caminho/final:/fix:ro \
  --entrypoint sh crocodilestick/calibre-web-automated:v4.0.8 /fix/aplica.sh
docker compose up -d
```

```sh
# aplica.sh
set -e
export PATH=/app/calibre:$PATH; L="--with-library /biblioteca"
calibredb $L add_format ID /fix/ID.epub
calibredb $L set_metadata ID -f "title:..." -f "authors:..." -f "series:..." -f "series_index:1" -f languages:por -f "comments:<p>...</p>"
calibredb $L embed_metadata ID
```

- Não montar a biblioteca em `/lib`: esconde as bibliotecas do sistema e o contêiner não inicia.
- `BrokenPipeError` ao encerrar o `calibredb` é inofensivo se terminar em `PRONTO`/sem erro de saída; conferir o resultado mesmo assim.

## Cuidados

- Não usar "buscar metadados" do site sem conferir: já trocou *Dom Casmurro* por outro livro e pôs em Nárnia os dados de outra edição e outro tradutor.
- Não reescrever a tradução. Só formatação, acentos e erros de digitalização.

