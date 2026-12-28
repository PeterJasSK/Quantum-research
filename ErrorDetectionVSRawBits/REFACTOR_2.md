# Refactor 2: druhé kolo pripomienok

**Uvod**
> Domeral som to na Feze a Kingstone, na tých istých qubitoch, všetko v jednom jobe. Rozdiel Bell
> mínus Hadamard je -0,020 (Fez) a -0,013 (Kingston) a po korekcii čítania sa nezmenší. Nie je to
> drift, čítanie ani počet meraných qubitov. H bez CZ dáva to isté ako celý Hadamardov beh, rozdiel
> vznikne až s prepletením. Prep 11 teda vylučuje len to, že CZ vyprázdňuje |11>, nie že CZ nemá
> vplyv na superpozíciu. Mechanizmus by som nechal ako otvorenú otázku.
>
> Prepočty: Serial m = 13 a Block M = 2000 nezmenili žiadny verdikt. DFT je už len na 10^6 bitoch,
> ale norma (2.6.7) odporúča minimum 1000 bitov, nie 10^6, takže to v článku ako požiadavku NIST
> neuvádzajme. Na tých istých qubitoch je bias Hadamard/Bell 0,0067/0,0175 (Fez) a 0,0085/0,0163
> (Marrakesh). Hĺbka po transpilácii je 3 a 7, bez virtuálnych RZ 1 a 3. Bell/Fez je 8,78 s/Mbit,
> máš pravdu. Mapa procesora je hotová vo vektore v ErrorDetectionVSRawBits/paper/fig_topology.pdf. Tabuľky sú v REFACTOR_2.md.


| # | Bod | Stav |
|---|---|---|
| 0 | Nevysvetlené p1: 0,50 v Hadamardovom behu, 0,49 v Bell behu | **Domerané.** Príčiny zúžené, mechanizmus zostáva otvorený |
| 1 | Serial s m = 13 | **Opravené** |
| 2 | Frequency Within Block s M = 2000 | **Opravené** |
| 3 | DFT len na sekvenciách po 10^6 bitov | **Opravené**, uvedený dôvod však v norme nie je |
| 4 | Hadamard vs Bell na tých istých qubitoch | **Opravené** |
| 5a | Hĺbka obvodov po transpilácii | **Opravené** |
| 5b | QPU čas na Mbit, len úplné bloky | **Opravené**: 8,78 je správne |
| 6 | Mapa procesora vo väčšom rozlíšení | **Opravené** |

## 0. Ten istý qubit, iné p1

> CZ bias nerobí, ale ten istý qubit má v Hadamardovom behu p1 okolo 0,50 a v Bell behu 0,49, kalibrácia čítania vysvetlí len polovicu

**Hotové:** jeden job na Feze (106 s QPU) a jeden na Kingstone (107 s), na qubitoch z behov
z 27. decembra. Okrem piatich požadovaných obvodov obsahoval každý job aj prípravu 11, celý
Hadamardov obvod a Bell obvod, aby sa všetko porovnávalo v rámci jednej kalibrácie.

| Priemerné p1 spárovaných qubitov | Fez namerané | Fez corrected | Kingston namerané | Kingston corrected |
|---|---|---|---|---|
| H na všetkých, merané všetky | 0,5054 | 0,5082 | 0,5009 | 0,5051 |
| H na všetkých, merané len spárované (bod 3) | 0,5055 | 0,5084 | 0,4998 | 0,5041 |
| H na prvom qubite, bez CZ (bod 2, prvé qubity) | 0,5071 | 0,5081 | 0,5008 | 0,5049 |
| Bell, všetky výsledky | 0,4854 | 0,4874 | 0,4878 | 0,4917 |
| Bell, po zahodení zakázaných výsledkov | 0,4849 | 0,4871 | 0,4873 | 0,4917 |
| **Bell mínus Hadamard** | **-0,0200(15)** | **-0,0208(16)** | **-0,0131(6)** | **-0,0134(7)** |

„corrected“ znamená opravené maticou čítania každého páru, odmeranou prípravou stavov 00, 01, 10 a 11 (bod 1).

- Nie je to drift: rozdiel vidno aj v rámci jedného jobu.
- Nie je to počet budených alebo meraných qubitov: ten zmení p1 najviac o 0,001.
- Nie je to čítanie: vysvetľuje asi tretinu biasu Bell párov, ale oba návrhy posúva rovnako, takže
  rozdiel medzi nimi sa po korekcii nezmenší.
- Rozdiel sa objaví, až keď je v obvode prepletenie (CZ a hradlá na druhom qubite páru).

**„CZ bias nerobí“ nie je celkom správne.** Test s prípravou 11 ukazuje len to, že CZ nevyprázdňuje
|11> (strata 0,0024 na Kingstone a 0,0036 na Feze bez dvoch zlých párov, ktoré stratili 0,21 a 0,48).
Malú koherentnú chybu by na |11> takmer nebolo vidno, na superpozícii však áno. Je to hypotéza, nie
výsledok. Článok by mal uvadzat mechanizmus ako otvorenú otázku.

## 1–3. NIST SP 800-22

Vysledok znova spustiť referenčný balík 2.1.2 na júlových bitoch s novými parametrami. 
Spustil som staré parametre a pri všetkých ôsmich prúdoch presne zreprodukovali uložené reporty.
Hviezdička = nesplnené kritérium. Had = Hadamard, F = Fez, M = Marrakesh, ext = po extrakcii.

| Test | Had/F surový | Had/F ext | Bell/F surový | Bell/F ext | Had/M surový | Had/M ext | Bell/M surový | Bell/M ext |
|---|---|---|---|---|---|---|---|---|
| Serial, m = 14 (staré) | 104/105 | 93/95 | 89/100* | 82/83 | 90/90 | 81/81 | 89/97* | 81/83 |
| **Serial, m = 13** | 105/105 | 95/95 | 85/100* | 81/83 | 88/90 | 80/81 | 82/97* | 82/83 |
| Block, M = 128 (staré) | 103/105 | 92/95 | 35/100* | 83/83 | 90/90 | 81/81 | 46/97* | 82/83 |
| **Block, M = 2000** | 103/105 | 95/95 | 0/100* | 81/83 | 88/90 | 80/81 | 0/97* | 83/83 |
| DFT, 10^5 bitov (staré) | 104/105 | 94/95 | 98/100 | 81/83 | 89/90 | 80/81 | 95/97 | 82/83 |
| **DFT, 10^6 bitov** | 10/10 | 9/9 | 10/10 | 7/8 | 9/9 | 7/8 | 9/9 | 8/8 |

- Žiadny verdikt sa nezmenil. Počty neúspešných testov zostávajú 2, 0, 7, 0, 3, 0, 7, 0, teraz z 8
  namiesto z 9 testov, lebo DFT sa na sekvenciách po 10^5 bitov už nepočíta.
- pri teste Serial (časť 2.11.7: m < log2(n) - 2) aj Block (časť 2.2.7:M > 0,01n, N < 100).
- **DFT:** SP 800-22 Rev. 1a, časť 2.6.7, odporúča aspoň **1000** bitov, nie 10^6. Staré výsledky DFT
  boli platné. Výsledky na 10^6 bitoch sú podľa požiadavky, v článku to však netreba uvádzať ako
  požiadavku NIST.
- 7/8 nie je neúspech: na verdikt je sekvencií príliš málo a jedna neúspešná z ôsmich vyjde náhodou
  asi v 8 % prípadov.

## 4. Hadamard vs Bell na tých istých fyzických qubitoch

Len qubity, ktoré patria do niektorého Bell páru.

| | Fez júl | Marrakesh júl | Fez december | Kingston december |
|---|---|---|---|---|
| Páry / qubity | 43 / 86 | 44 / 88 | 44 / 88 | 42 / 84 |
| Priemerné p1, Hadamard | 0,5026 | 0,4974 | 0,5079 | 0,5011 |
| Priemerné p1, Bell (všetky výsledky) | 0,4830 | 0,4843 | 0,4874 | 0,4885 |
| Rozdiel | -0,0196(8) | -0,0131(13) | -0,0206(15) | -0,0126(8) |
| Nižšie p1 v Bell behu | 85 z 86 | 84 z 88 | 88 z 88 | 79 z 84 |
| Priemerný bias, Hadamard | 0,0067 | 0,0085 | 0,0117 | 0,0080 |
| Priemerný bias, Bell (po zahodení) | 0,0175 | 0,0163 | 0,0187 | 0,0119 |
| Pomer | 2,6 | 1,9 | 1,6 | 1,5 |

Výber qubitov rozdiel nevysvetľuje.

## 5. Hĺbka a QPU čas

**Hĺbka** rovnaká na všetkých procesoroch, bez merania:

| | Hadamard | Bell |
|---|---|---|
| Logický obvod | 1 | 2 |
| Po transpilácii (RZ, SX, CZ) | **3** | **7** |
| Len fyzické hradlá (RZ je virtuálne) | 1 | 3 |

Júlové joby sa zo súčasného IBM účtu nedali stiahnuť, preto boli júlové obvody znova transpilované
z uložených qubitov (Qiskit 2.3.1, v júli bol použitý 2.5.0). Decembrové obvody boli načítané späť
z IBM a majú rovnakú hĺbku.

**QPU čas na extrahovaný Mbit** úplné bloky po 10 000 bitov:

| | Bloky | Extrahované bity | QPU s | Shoty/Mbit | QPU s/Mbit | USD/Mbit |
|---|---|---|---|---|---|---|
| Had/Fez | 1 054 | 9 548 186 | 26 | 8 902 | 2,723 | 4,36 |
| Bell/Fez | 1 001 | 8 316 308 | 73 | 28 859 | **8,778** | 14,04 |
| Had/Marrakesh | 904 | 8 161 312 | 26 | 9 802 | 3,186 | 5,10 |
| Bell/Marrakesh | 979 | 8 376 324 | 74 | 27 458 | 8,834 | 14,14 |

8,78 je správne. Starých 8,77 započítavalo aj neúplný posledný blok. Pomery zostávajú
3,22 a 2,77. Opravené v `paper_analysis.py` a v uložených JSON súboroch.

## 6. Mapa procesora

**Hotové:** `topology_figure.py` vytvorí `paper/fig_topology.pdf` (vektor) a `.png` (600 dpi). Starý
`topology.png` nebol spravny. Nová mapa je nakreslená z uložených qubitov a párov oboch procesorov.

