#!/usr/bin/env python3
"""Testes de livros/auto.py com um livro inventado: python3 livros/testes.py"""
import collections, os, sys, tempfile, unittest, zipfile
from unittest.mock import patch
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auto, revisar as R

BASE = collections.Counter({w: 9 for w in ('jogava bola joga menino não sou via viu carro parado disse perto detê sentou longe amigo dos elfos '
                                           'verde escuro lado chuva noite rua casa velho homem gostaria por naquela derrubar').split()})
PAL = auto.Palavras(BASE, collections.Counter())


def livro(caminho, caps, nav=True):
    with zipfile.ZipFile(caminho, 'w') as z:
        z.writestr('mimetype', 'application/epub+zip')
        z.writestr('META-INF/container.xml', '<container><rootfiles><rootfile full-path="c.opf"/></rootfiles></container>')
        n = range(len(caps))
        z.writestr('c.opf', '<package xmlns:dc="x"><metadata><dc:title>Livro</dc:title><dc:identifier>1</dc:identifier></metadata><manifest>'
                   + ''.join(f'<item id="p{k}" href="p{k}.xhtml" media-type="application/xhtml+xml"/>' for k in n)
                   + '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/></manifest><spine toc="ncx">'
                   + ''.join(f'<itemref idref="p{k}"/>' for k in n) + '</spine></package>')
        z.writestr('toc.ncx', '<ncx><navMap>' + ''.join(f'<navPoint><navLabel><text>{c[0]}</text></navLabel><content src="p{k}.xhtml"/></navPoint>' for k, c in enumerate(caps)) + '</navMap></ncx>')
        for k, c in enumerate(caps):
            z.writestr(f'p{k}.xhtml', '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title></head><body>' + '\n'.join(f'<p>{t}</p>' for t in c) + '</body></html>')


def textos(p): return [t for _, _, t in R.blocos(*R.abrir(p)[0:3:2])]


class Trocas(unittest.TestCase):
    def test_aceita(self):
        for de, para in (('joga va', 'jogava'), ('eviu', 'e viu'), ('disse - se', 'disse-se'), ('derrubálo', 'derrubá-lo'), ('sentou -se', 'sentou-se'), ('jo- gava', 'jogava')):
            with self.subTest(de): self.assertTrue(auto.troca_valida(de, para, PAL))

    def test_recusa(self):
        for de, para in (('va bola', 'a bola'), ('nsou', 'não sou'), ('por perto', 'porperto'), ('amigo - dos-elfos', 'amigo dos-elfos'),
                         ('menino joga', 'meninojoga'), ('verde - escuro', 'verde — escuro'), ('pêlo', 'pê-lo'), ('x', 'x')):
            with self.subTest(de): self.assertFalse(auto.troca_valida(de, para, PAL))


class Certos(unittest.TestCase):
    def test_so_o_que_nao_tem_duvida(self):
        pal = auto.Palavras(collections.Counter({w: 9 for w in 'dez som para param num rio virou sentou'.split()}), collections.Counter())
        self.assertEqual(auto.certos(['Ele virou -se n um rio.', 'O som de z e o para m aspirado.', 'Ela - se sentou - lhe'], pal),
                         {0: [('virou -se', 'virou-se'), ('n um', 'num')], 2: [('sentou - lhe', 'sentou-lhe')]})


class Livro(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.d = t.name + '/'
        self.caps = [['Capítulo 1', 'O menino joga va <i>bola</i> na rua.', '- Vamos - disse ele.', 'Eu nsou o velho.'],
                     ['Capítulo 2', 'Foram á casa &amp; ficaram.', 'Baixe em www.exemplo.com gratis']]
        livro(self.d + 'a.epub', self.caps)

    def revisa(self, resposta):
        with patch.object(auto, 'codex', side_effect=resposta), patch.object(auto.sqlite3, 'connect', side_effect=self.catalogo):
            return auto.revisa(self.d + 'a.epub', self.d + 'b.epub', dict(titulo='Livro', autor='Ana', serie='', numero=1, editora='', sinopse='', tags=[]), BASE)

    def catalogo(self, *a, **k):
        import sqlite3
        c = auto.sqlite3.dbapi2.Connection(':memory:'); c.executescript("create table series(name); create table tags(name); insert into tags values('Fantasia')")
        return c

    def test_revisao_completa_com_duvida(self):
        def cx(p, e):
            if 'correcoes' in e['properties']:
                r = []
                for l in p.split('DADOS\n')[1].splitlines():
                    k, _, t = l.partition('. ')
                    r += [{'id': int(k), 'de': a, 'para': b} for a, b in (('joga va', 'jogava'), ('nsou', 'não sou')) if a in t]
                return {'correcoes': r}
            return dict(aspas_sao_falas=False, paginas_de_site=[], coletanea=False, titulo='Livro', autor='Outra Pessoa', serie='', numero=0,
                        editora='Editora Falsa', isbn='9788520924112', categorias=['Fantasia', 'Inventada'], sinopse='')
        rel = self.revisa(cx); T = textos(self.d + 'b.epub')
        self.assertIn('O menino jogava bola na rua.', T); self.assertIn('— Vamos — disse ele.', T); self.assertIn('Foram à casa & ficaram.', T)
        self.assertEqual(rel['meta'], {'tags': ['Fantasia']})
        self.assertIn('autor', [q['tipo'] for q in rel['perguntas']])

    def test_sem_codex_ainda_corrige_o_mecanico(self):
        rel = self.revisa(RuntimeError('sem cota'))
        self.assertFalse(rel['codex']); self.assertIn('Foram à casa & ficaram.', textos(self.d + 'b.epub')); self.assertIn('O menino joga va bola na rua.', textos(self.d + 'b.epub'))

    def test_respostas(self):
        q = {'tipo': 'troca', 'de': 'nsou', 'valor': 'não sou', 'trecho': 'Eu nsou o velho.'}
        for r, esperado in (('s', 'Eu não sou o velho.'), ('nem sou', 'Eu nem sou o velho.')):
            m, falhou = auto.aplica_respostas(self.d + 'a.epub', self.d + 'c.epub', [(q, r), ({'tipo': 'serie', 'valor': 'X 1'}, 'As Crônicas de Nárnia, 3')])
            self.assertEqual((m, falhou), ({'serie': 'As Crônicas de Nárnia', 'numero': 3.0}, [])); self.assertIn(esperado, textos(self.d + 'c.epub'))
        _, falhou = auto.aplica_respostas(self.d + 'a.epub', self.d + 'c.epub', [({**q, 'de': 'sumiu'}, 's')]); self.assertEqual(falhou, ['sumiu'])

    def test_texto_perdido_barra_o_livro(self):
        livro(self.d + 'x.epub', [self.caps[0], self.caps[1][:2]])
        with self.assertRaises(auto.Falha): auto.confere(self.d + 'a.epub', self.d + 'x.epub', [])


if __name__ == '__main__':
    unittest.main()
