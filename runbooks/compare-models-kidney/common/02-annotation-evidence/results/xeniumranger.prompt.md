# SYSTEM
You are an expert in single-cell and spatial transcriptomics and in human tissue biology. You annotate the latent factors of a factor model (topic model) fitted to spatial transcriptomics. Each factor is a gene program: it may correspond to a cell type or cell state, or to a transcriptional program shared by several cell types. You annotate all factors of a dataset together, using the contrasts between factors to decide what each one is.

# USER
Organism: human
Tissue context(s) of the dataset: kidney (IgA nephropathy study)
Annotation mode: cell types (including cell states/subtypes)

How to read the evidence
- marker_genes: the factor's most characteristic genes, most characteristic first. They interleave the top genes by chi-square significance and the top genes by fold enrichment against all other factors, so the list mixes abundant markers with highly specific rare ones.
- abundance: the factor's share of all counts ("major" >= 0.5 %, "minor", "trace" < 0.1 %). de_support: how many genes are significantly enriched in the factor ("strong" > 150, "moderate", "weak" <= 30). A trace factor with weak support and marker genes that share no coherent biology is usually noise or a very rare population: say so with low confidence rather than forcing a label.
- marker_specificity: for each marker gene, "exclusive" (at least half of its expression is in this factor), "highest" (this factor expresses it most), "top3" (among its three highest factors) or "shared" (other factors express it more). Exclusive and highest genes define the factor; shared genes are context.

Additional evidence (cartoagent; not part of cartloader's scheme)
- family: xeniumranger labels are Leiden clusters of segmented cells, i.e. cell types; their profiles are the clusters' pseudobulk. Read "factor" as "cluster". Mixed clusters are common (spill-over from neighbouring cells, doublets, a whole compartment in one cluster): say so in the label rather than picking one type.
- layer: dataset kidney-sc, layer xeniumranger (Leiden clusters of segmented cells (cell types), their cluster profiles decoded per pixel; 24 labels). Profiles: xeniumranger-pseudobulk.tsv.gz; DE: xeniumranger-bulk-de.tsv.
- gene panel (375 genes in the profiles; genes absent from this list cannot appear in any evidence): ABCC11, ACE2, ACKR1, ACTA2, ACTG2, ADAM28, ADAMTS1, ADGRE1, ADGRL4, ADH1C, ADH4, ADIPOQ, AGER, AGR3, AHSP, AIF1, ALAS2, ALDH1A3, AMY2A, ANGPT2, ANPEP, APCDD1, APOA5, APOBEC3A, APOLD1, AQP2, AQP3, AQP8, AQP9, AR, ARFGEF3, ASCL1, ASCL3, ASPN, BAMBI, BANK1, BASP1, BBOX1, BCL2L11, BMX, BTNL9, C15orf48, C1orf162, C1orf194, C20orf85, C5orf46, C6orf118, C7, CA4, CAPN8, CAV1, CAVIN1, CAVIN2, CCDC39, CCDC78, CCL19, CCL27, CCL5, CCNB2, CCR2, CCR7, CD14, CD163, CD19, CD1A, CD1C, CD1E, CD2, CD247, CD27, CD274, CD28, CD300E, CD34, CD3D, CD3E, CD4, CD5L, CD68, CD69, CD70, CD79A, CD83, CD86, CD8A, CD93, CDH16, CDK1, CENPF, CFAP53, CFB, CFHR1, CFHR3, CFTR, CHGA, CLCA1, CLCA2, CLEC10A, CLEC14A, CLEC4E, CLECL1, CLIC6, CNN1, COCH, COL17A1, COL5A2, CPA3, CRHBP, CRISPLD2, CSF2RA, CSF3, CTLA4, CTSG, CTSK, CXCL10, CXCL2, CXCL6, CXCL9, CXCR4, CYP1A1, CYP2A7, CYP2B6, CYP2F1, CYP3A4, CYP4B1, CYTIP, DERL3, DES, DIRAS3, DMBT1, DNAAF1, DNASE1L3, DPEP1, DPT, DST, DUSP2, ECSCR, EDN1, EDNRB, EGFL7, EGFR, EHF, ELF5, EPCAM, ERBB2, ERG, ESR1, FAS, FBLN1, FBN1, FCER1A, FCGR1A, FCGR3A, FCN1, FCN2, FGFBP1, FGFBP2, FGL2, FHL2, FKBP11, FOXA1, FOXI1, FOXJ1, FOXP3, FSTL3, FXYD2, GATA2, GATM, GCG, GDF15, GEM, GHRL, GKN2, GLIPR1, GLYATL1, GNG11, GNLY, GPC1, GPC3, GPR183, GPRC5A, GPX2, GYPA, GYPB, GZMA, GZMB, GZMK, HAMP, HAVCR2, HEMGN, HEPACAM2, HES4, HIGD1B, HLA-DQB2, HMGCS2, HPGDS, HPX, IGF1, IGSF6, IL1R2, IL1RL1, IL2RA, IL3RA, IL7R, INMT, INS, IRF8, KCNK3, KCNMA1, KIT, KLK11, KLRB1, KLRC1, KLRD1, KNG1, KRT20, KRT7, LAG3, LAMP3, LGI4, LGR5, LIF, LILRA4, LILRA5, LILRB2, LILRB4, LPL, LTBP2, LY86, LYVE1, MALL, MAMDC2, MARCO, MCEMP1, MCF2L, MDM2, MEDAG, MEF2C, MEST, MET, MFAP5, MKI67, MLANA, MLPH, MMRN1, MMRN2, MNDA, MPEG1, MRC1, MS4A1, MS4A2, MS4A4A, MS4A6A, MTRNR2L11, MYC, MYH11, MYLK, MZB1, NAT8, NKG7, NPDC1, NTN4, OGN, OPRPN, PCNA, PCOLCE, PCP4, PCSK2, PDCD1, PDGFRA, PDGFRB, PDPN, PEBP4, PECAM1, PGR, PLA2G7, PLAC9, PLCG2, PLD4, PLIN4, PMP22, PPARG, PPP1R1A, PPP1R1B, PPY, PRDM1, PRF1, PRG4, PROX1, PTGDS, PTN, PTPRC, PVALB, RAMP2, RAPGEF3, RBP5, RERGL, RETN, RGS16, RIDA, RND1, RTKN2, S100A1, S100A12, SCGB2A1, SCGN, SELE, SELL, SEMA3C, SERPINB2, SERPINB3, SERPINB9, SFRP2, SFRP4, SFTA2, SH2D3C, SLAMF1, SLAMF7, SLC18A2, SLC22A8, SLC26A2, SLC26A3, SLC4A1, SMIM24, SMYD2, SNAI1, SNCA, SNCG, SNTN, SOX17, SOX18, SOX2, SPDEF, SPI1, SPIB, SRPX, SST, STC1, STC2, STEAP4, TAC1, TAT, TBX3, TCF15, TCF4, TCIM, TCL1A, TENT5C, TFF2, TFPI, THAP2, THBS2, THY1, TIMP4, TM4SF18, TM4SF4, TMC5, TMEM100, TMEM174, TMEM52B, TNC, TNFRSF13B, TNFRSF17, TNFRSF9, TOP2A, TRAC, TREM2, TSPAN19, UBE2C, UMOD, UPK3B, VCAN, VSIG4, VWA5A, VWF
- cartoagent: a trailing "cartoagent" key on a factor line holds evidence computed by cartoagent:
- cartoagent.roi: for named groups of regions in Sample xenium-human-kidney-igan-bull2024-20260615-sc (glomeruli: 5 region(s), 1.77% of molecules; infiltrate: 1 region(s), 5.74% of molecules), the share of the factor's decoded mass inside the group and its enrichment (that share divided by the group's share of all molecules; 1 = no enrichment). Region names are hints from the analyst, not labels: a factor can sit in a structure without being its defining cell type.
- cartoagent.neighbours: spatial neighbours in Sample xenium-human-kidney-igan-bull2024-20260615-sc, from 20 um squares. self = share of the factor's neighbourhood mass that is the factor itself (other molecules in the same square; each molecule's pairing with itself excluded; high = compact structures or large cells, low = scattered or mixed). squares = the most enriched other factors (by id) in the same squares, with their share of the neighbourhood and the fold over their overall share. hotspots = the factors whose mean share in the factor's top 1% of squares is highest, as the fold over their mean share in all squares (folds above 1 only), each with the number of factors that list it among their hotspot neighbours. cited_by = that number for the factor itself: a factor cited by many (often abundant or diffuse) is common company, not evidence of coherence. Spatial neighbours help separate e.g. a structure's cell types or a lining from its interior.

Candidate labels (suggestions, not a closed list). Format: label [kind]: canonical markers
(none provided)

Factors to annotate in this request (JSON, one per line):
{"id": "0", "marker_genes": ["UMOD", "SST", "MEST", "CAPN8", "FGL2", "CA4", "PPP1R1B", "TCIM", "EHF", "FXYD2", "RAPGEF3", "COL17A1", "KNG1", "KRT7"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"UMOD": "top3", "SST": "top3", "MEST": "highest", "CAPN8": "highest", "FGL2": "highest", "CA4": "highest", "PPP1R1B": "highest", "TCIM": "top3", "EHF": "top3", "FXYD2": "shared", "RAPGEF3": "top3", "COL17A1": "shared", "KNG1": "shared", "KRT7": "shared"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.4% of mass, x0.1"}, "neighbours": {"self": "62%", "squares": "4 23% (x2.2), 16 5% (x2.1), 15 34% (x1.3), 19 3% (x1.1), 23 14% (x1.1)", "hotspots": "none", "cited_by": "2 of 22"}}}
{"id": "1", "marker_genes": ["GATM", "THY1", "SMIM24", "NAT8", "SLC22A8", "ANPEP", "BBOX1", "GLYATL1", "RBP5", "ACE2", "DPEP1"], "abundance": "minor", "de_support": "weak", "marker_specificity": {"GATM": "top3", "THY1": "highest", "SMIM24": "top3", "NAT8": "top3", "SLC22A8": "top3", "ANPEP": "top3", "BBOX1": "shared", "GLYATL1": "shared", "RBP5": "shared", "ACE2": "shared", "DPEP1": "top3"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.0% of mass, x0.0"}, "neighbours": {"self": "52%", "squares": "9 19% (x5.0), 13 40% (x2.6), 10 8% (x1.4), 15 24% (x1.0), 19 2% (x0.7)", "hotspots": "9 x1.6 (cited by 2)", "cited_by": "2 of 22"}}}
{"id": "2", "marker_genes": ["ANPEP", "GLYATL1", "NAT8", "COCH", "ACE2", "GATM", "SMIM24", "BBOX1", "TMEM174", "RBP5", "DNAAF1", "STC2", "RIDA", "GYPA"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"ANPEP": "highest", "GLYATL1": "top3", "NAT8": "highest", "COCH": "top3", "ACE2": "top3", "GATM": "top3", "SMIM24": "shared", "BBOX1": "highest", "TMEM174": "top3", "RBP5": "highest", "DNAAF1": "top3", "STC2": "top3", "RIDA": "highest", "GYPA": "top3"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.0% of mass, x0.0"}, "neighbours": {"self": "65%", "squares": "9 9% (x2.2), 10 11% (x1.7), 4 17% (x1.7), 16 3% (x1.0), 13 15% (x1.0)", "hotspots": "none", "cited_by": "0 of 22"}}}
{"id": "4", "marker_genes": ["UMOD", "KNG1", "PROX1", "TMEM52B", "PPP1R1A", "FXYD2", "CDH16", "PPP1R1B", "ARFGEF3", "PVALB", "LPL", "CA4", "DIRAS3"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"UMOD": "highest", "KNG1": "top3", "PROX1": "top3", "TMEM52B": "top3", "PPP1R1A": "highest", "FXYD2": "top3", "CDH16": "shared", "PPP1R1B": "top3", "ARFGEF3": "top3", "PVALB": "shared", "LPL": "top3", "CA4": "top3", "DIRAS3": "shared"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.0% of mass, x0.0"}, "neighbours": {"self": "81%", "squares": "17 5% (x16.9), 0 20% (x4.0), 19 5% (x1.5), 2 7% (x1.3), 10 8% (x1.3)", "hotspots": "none", "cited_by": "1 of 22"}}}
{"id": "5", "marker_genes": ["AQP2", "HMGCS2", "ELF5", "STC1", "AQP3", "ADH1C", "EPCAM", "GATA2", "CDH16", "EHF", "EDN1"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"AQP2": "highest", "HMGCS2": "highest", "ELF5": "highest", "STC1": "highest", "AQP3": "highest", "ADH1C": "highest", "EPCAM": "top3", "GATA2": "highest", "CDH16": "top3", "EHF": "highest", "EDN1": "top3"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.1% of mass, x0.0"}, "neighbours": {"self": "78%", "squares": "14 17% (x23.7), 11 18% (x10.4), 8 4% (x3.4), 10 9% (x1.4), 15 29% (x1.1)", "hotspots": "none", "cited_by": "3 of 22"}}}
{"id": "6", "marker_genes": ["TMEM52B", "KNG1", "PROX1", "FXYD2", "PVALB", "GDF15", "CDH16", "GPX2", "LPL", "AMY2A", "EPCAM"], "abundance": "major", "de_support": "weak", "marker_specificity": {"TMEM52B": "highest", "KNG1": "highest", "PROX1": "highest", "FXYD2": "highest", "PVALB": "top3", "GDF15": "highest", "CDH16": "shared", "GPX2": "shared", "LPL": "top3", "AMY2A": "highest", "EPCAM": "shared"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.0% of mass, x0.0"}, "neighbours": {"self": "77%", "squares": "11 15% (x8.7), 8 7% (x6.5), 19 7% (x2.2), 10 10% (x1.7), 16 4% (x1.4)", "hotspots": "none", "cited_by": "2 of 22"}}}
{"id": "8", "marker_genes": ["TMEM52B", "PVALB", "CDH16", "KNG1", "FXYD2", "SLC4A1", "EPCAM", "HMGCS2", "AMY2A", "PLCG2", "LTBP2", "GATA2"], "abundance": "minor", "de_support": "weak", "marker_specificity": {"TMEM52B": "top3", "PVALB": "highest", "CDH16": "highest", "KNG1": "top3", "FXYD2": "top3", "SLC4A1": "top3", "EPCAM": "shared", "HMGCS2": "shared", "AMY2A": "top3", "PLCG2": "top3", "LTBP2": "highest", "GATA2": "shared"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.6% of mass, x0.1"}, "neighbours": {"self": "41%", "squares": "14 19% (x26.6), 11 32% (x19.4), 6 7% (x2.6), 5 6% (x1.5), 10 8% (x1.4)", "hotspots": "14 x20.2 (cited by 2), 11 x11.7 (cited by 2), 6 x1.4 (cited by 2), 5 x1.1 (cited by 3)", "cited_by": "3 of 22"}}}
{"id": "9", "marker_genes": ["CXCL6", "SCGN", "MET", "NTN4", "TM4SF4", "TNC", "CLIC6", "MYC", "FSTL3", "LIF", "ANPEP", "BAMBI", "TFPI", "CXCL2"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"CXCL6": "highest", "SCGN": "highest", "MET": "top3", "NTN4": "highest", "TM4SF4": "top3", "TNC": "top3", "CLIC6": "highest", "MYC": "highest", "FSTL3": "highest", "LIF": "top3", "ANPEP": "shared", "BAMBI": "top3", "TFPI": "highest", "CXCL2": "highest"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.1% of mass, x0.0"}, "neighbours": {"self": "68%", "squares": "1 7% (x6.2), 16 5% (x1.8), 15 39% (x1.5), 2 7% (x1.3), 23 15% (x1.1)", "hotspots": "none", "cited_by": "2 of 22"}}}
{"id": "10", "marker_genes": ["PECAM1", "ACKR1", "CD34", "DNASE1L3", "ADGRL4", "SELE", "SOX18", "MMRN2", "ECSCR", "EGFL7", "TM4SF18", "VWF", "CD93", "GNG11", "MMRN1"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"PECAM1": "top3", "ACKR1": "highest", "CD34": "top3", "DNASE1L3": "highest", "ADGRL4": "top3", "SELE": "top3", "SOX18": "top3", "MMRN2": "highest", "ECSCR": "top3", "EGFL7": "top3", "TM4SF18": "highest", "VWF": "highest", "CD93": "highest", "GNG11": "top3", "MMRN1": "highest"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "4.6% of mass, x0.8"}, "neighbours": {"self": "32%", "squares": "15 40% (x1.5), 11 3% (x1.5), 23 16% (x1.3), 13 14% (x0.8), 0 4% (x0.7)", "hotspots": "21 x2.0 (cited by 3)", "cited_by": "1 of 22"}}}
{"id": "11", "marker_genes": ["SLC4A1", "KIT", "CFTR", "FOXI1", "HEPACAM2", "PLCG2", "SEMA3C", "CYP1A1", "AQP2", "EPCAM", "GATA2", "HMGCS2", "STC1"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"SLC4A1": "exclusive", "KIT": "exclusive", "CFTR": "highest", "FOXI1": "exclusive", "HEPACAM2": "highest", "PLCG2": "highest", "SEMA3C": "highest", "CYP1A1": "top3", "AQP2": "shared", "EPCAM": "top3", "GATA2": "shared", "HMGCS2": "top3", "STC1": "shared"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.4% of mass, x0.1"}, "neighbours": {"self": "45%", "squares": "8 20% (x19.7), 14 7% (x10.4), 5 19% (x4.6), 6 9% (x3.5), 10 8% (x1.4)", "hotspots": "8 x10.5 (cited by 3), 14 x6.4 (cited by 2), 6 x2.7 (cited by 2), 5 x1.0 (cited by 3)", "cited_by": "2 of 22"}}}
{"id": "12", "marker_genes": ["PDPN", "CHGA", "AIF1", "PTGDS", "SNCA", "GPRC5A", "BAMBI", "IGF1", "PEBP4", "DST", "RND1", "MYLK"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"PDPN": "exclusive", "CHGA": "top3", "AIF1": "highest", "PTGDS": "exclusive", "SNCA": "exclusive", "GPRC5A": "highest", "BAMBI": "highest", "IGF1": "exclusive", "PEBP4": "top3", "DST": "highest", "RND1": "top3", "MYLK": "highest"}, "cartoagent": {"roi": {"glomeruli": "41.6% of mass, x23.4", "infiltrate": "0.8% of mass, x0.1"}, "neighbours": {"self": "46%", "squares": "22 13% (x13.6), 19 38% (x12.7), 9 5% (x1.3), 16 3% (x1.3), 15 24% (x1.0)", "hotspots": "19 x7.1 (cited by 5), 22 x5.1 (cited by 4)", "cited_by": "4 of 22"}}}
{"id": "13", "marker_genes": ["GATM", "CYP2B6", "SLC22A8", "SMIM24", "DPEP1", "NAT8", "TMEM174", "ANPEP", "CYP3A4", "RBP5", "BBOX1", "RIDA", "S100A1"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"GATM": "highest", "CYP2B6": "top3", "SLC22A8": "highest", "SMIM24": "highest", "DPEP1": "highest", "NAT8": "shared", "TMEM174": "highest", "ANPEP": "top3", "CYP3A4": "top3", "RBP5": "top3", "BBOX1": "top3", "RIDA": "top3", "S100A1": "highest"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.0% of mass, x0.0"}, "neighbours": {"self": "79%", "squares": "1 8% (x6.2), 10 21% (x3.0), 9 6% (x1.3), 19 5% (x1.3), 6 4% (x1.2)", "hotspots": "none", "cited_by": "0 of 22"}}}
{"id": "14", "marker_genes": ["FOXI1", "HEPACAM2", "SLC4A1", "AQP2", "KIT", "PLCG2", "SCGB2A1", "CDH16", "HMGCS2", "KRT7", "ASCL3", "PVALB", "EPCAM", "GATA2"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"FOXI1": "top3", "HEPACAM2": "top3", "SLC4A1": "top3", "AQP2": "top3", "KIT": "top3", "PLCG2": "top3", "SCGB2A1": "top3", "CDH16": "top3", "HMGCS2": "top3", "KRT7": "highest", "ASCL3": "top3", "PVALB": "top3", "EPCAM": "shared", "GATA2": "top3"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.6% of mass, x0.1"}, "neighbours": {"self": "44%", "squares": "8 24% (x24.2), 5 39% (x9.5), 11 15% (x9.3), 10 3% (x0.6), 15 9% (x0.4)", "hotspots": "8 x19.2 (cited by 3), 11 x7.6 (cited by 2), 5 x6.2 (cited by 3), 21 x1.5 (cited by 3)", "cited_by": "2 of 22"}}}
{"id": "15", "marker_genes": ["C7", "DES", "ACTA2", "CNN1", "FBLN1", "MYH11", "PDGFRB", "OGN", "PDGFRA", "SFRP4", "RERGL", "EDNRB", "PTN", "LGI4", "VCAN", "SFRP2", "MYLK"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"C7": "highest", "DES": "highest", "ACTA2": "highest", "CNN1": "highest", "FBLN1": "highest", "MYH11": "highest", "PDGFRB": "top3", "OGN": "highest", "PDGFRA": "highest", "SFRP4": "highest", "RERGL": "top3", "EDNRB": "highest", "PTN": "highest", "LGI4": "top3", "VCAN": "top3", "SFRP2": "top3", "MYLK": "top3"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "2.5% of mass, x0.4"}, "neighbours": {"self": "59%", "squares": "10 15% (x1.9), 23 29% (x1.8), 16 5% (x1.5), 19 5% (x1.3), 0 7% (x1.2)", "hotspots": "none", "cited_by": "0 of 22"}}}
{"id": "16", "marker_genes": ["MET", "CXCL6", "TNC", "LIF", "MLPH", "KRT7", "SCGB2A1", "EPCAM", "SFTA2", "NTN4", "CLIC6", "ADAMTS1", "AGR3", "FSTL3", "CFB", "FOXJ1"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"MET": "highest", "CXCL6": "top3", "TNC": "highest", "LIF": "highest", "MLPH": "shared", "KRT7": "top3", "SCGB2A1": "top3", "EPCAM": "shared", "SFTA2": "shared", "NTN4": "top3", "CLIC6": "top3", "ADAMTS1": "top3", "AGR3": "top3", "FSTL3": "top3", "CFB": "highest", "FOXJ1": "shared"}, "cartoagent": {"roi": {"glomeruli": "0.3% of mass, x0.1", "infiltrate": "0.3% of mass, x0.0"}, "neighbours": {"self": "56%", "squares": "20 12% (x12.7), 0 9% (x1.9), 15 39% (x1.5), 9 5% (x1.3), 23 12% (x0.9)", "hotspots": "20 x1.4 (cited by 2), 18 x1.1 (cited by 2)", "cited_by": "2 of 22"}}}
{"id": "17", "marker_genes": ["UMOD", "IL1RL1", "KNG1", "CRHBP", "PPP1R1A", "PPP1R1B", "TCIM", "BTNL9", "CD34", "FGL2", "CA4", "TMEM52B", "RAMP2"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"UMOD": "top3", "IL1RL1": "top3", "KNG1": "shared", "CRHBP": "shared", "PPP1R1A": "top3", "PPP1R1B": "top3", "TCIM": "shared", "BTNL9": "top3", "CD34": "shared", "FGL2": "top3", "CA4": "top3", "TMEM52B": "shared", "RAMP2": "top3"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.0% of mass, x0.0"}, "neighbours": {"self": "13%", "squares": "4 49% (x5.0), 0 13% (x2.9), 10 7% (x1.3), 19 4% (x1.2), 15 17% (x0.7)", "hotspots": "4 x4.2 (cited by 1), 0 x1.9 (cited by 2), 10 x1.6 (cited by 1), 19 x1.1 (cited by 5)", "cited_by": "0 of 22"}}}
{"id": "18", "marker_genes": ["FHL2", "ADAMTS1", "EPCAM", "KRT7", "MET", "NTN4", "TCIM", "FGL2"], "abundance": "trace", "de_support": "weak", "marker_specificity": {"FHL2": "highest", "ADAMTS1": "highest", "EPCAM": "shared", "KRT7": "top3", "MET": "top3", "NTN4": "shared", "TCIM": "shared", "FGL2": "shared"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.2% of mass, x0.0"}, "neighbours": {"self": "14%", "squares": "16 16% (x6.6), 0 16% (x3.4), 20 2% (x2.4), 6 6% (x2.2), 9 5% (x1.3)", "hotspots": "16 x5.9 (cited by 2), 0 x3.2 (cited by 2), 8 x1.8 (cited by 3), 9 x1.6 (cited by 2), 20 x1.5 (cited by 2)", "cited_by": "2 of 22"}}}
{"id": "19", "marker_genes": ["CD34", "ADIPOQ", "BTNL9", "SOX17", "PECAM1", "TIMP4", "RAMP2", "CRHBP", "TCIM", "TCF15", "IL1RL1", "ADGRL4", "PLIN4", "EGFL7", "LPL"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"CD34": "highest", "ADIPOQ": "exclusive", "BTNL9": "exclusive", "SOX17": "highest", "PECAM1": "highest", "TIMP4": "highest", "RAMP2": "highest", "CRHBP": "highest", "TCIM": "highest", "TCF15": "top3", "IL1RL1": "top3", "ADGRL4": "highest", "PLIN4": "highest", "EGFL7": "highest", "LPL": "highest"}, "cartoagent": {"roi": {"glomeruli": "28.8% of mass, x16.3", "infiltrate": "0.4% of mass, x0.1"}, "neighbours": {"self": "43%", "squares": "22 14% (x14.9), 12 8% (x10.0), 15 32% (x1.3), 6 3% (x1.2), 0 5% (x1.0)", "hotspots": "22 x7.3 (cited by 4), 12 x2.9 (cited by 4)", "cited_by": "5 of 22"}}}
{"id": "20", "marker_genes": ["EPCAM", "AGR3", "AQP2", "SNCG", "MLPH", "CDH16", "IL1R2", "ELF5", "EHF", "GATA2", "STC1"], "abundance": "minor", "de_support": "moderate", "marker_specificity": {"EPCAM": "highest", "AGR3": "highest", "AQP2": "top3", "SNCG": "highest", "MLPH": "highest", "CDH16": "shared", "IL1R2": "highest", "ELF5": "top3", "EHF": "top3", "GATA2": "top3", "STC1": "top3"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.1% of mass, x0.0"}, "neighbours": {"self": "61%", "squares": "16 37% (x15.2), 11 5% (x3.0), 15 37% (x1.5), 19 2% (x0.7), 10 3% (x0.5)", "hotspots": "16 x6.4 (cited by 2), 18 x1.1 (cited by 2)", "cited_by": "2 of 22"}}}
{"id": "21", "marker_genes": ["GLYATL1", "NAT8", "SMIM24", "ANPEP", "GATM"], "abundance": "trace", "de_support": "weak", "marker_specificity": {"GLYATL1": "highest", "NAT8": "top3", "SMIM24": "shared", "ANPEP": "shared", "GATM": "shared"}, "cartoagent": {"roi": {"glomeruli": "0.0% of mass, x0.0", "infiltrate": "0.0% of mass, x0.0"}, "neighbours": {"self": "26%", "squares": "2 31% (x6.2), 5 10% (x2.4), 10 8% (x1.3), 23 15% (x1.2), 13 16% (x1.1)", "hotspots": "12 x8.1 (cited by 4), 3 x6.8 (cited by 1), 19 x3.3 (cited by 5), 22 x3.1 (cited by 4), 1 x2.8 (cited by 2)", "cited_by": "3 of 22"}}}
{"id": "22", "marker_genes": ["IL1RL1", "MS4A2", "CPA3", "CTSG", "INMT", "SLC18A2", "PDGFRB", "KIT", "TBX3", "HPGDS", "PPARG", "CRHBP"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"IL1RL1": "exclusive", "MS4A2": "exclusive", "CPA3": "exclusive", "CTSG": "exclusive", "INMT": "highest", "SLC18A2": "exclusive", "PDGFRB": "highest", "KIT": "top3", "TBX3": "highest", "HPGDS": "top3", "PPARG": "highest", "CRHBP": "top3"}, "cartoagent": {"roi": {"glomeruli": "60.9% of mass, x34.3", "infiltrate": "0.3% of mass, x0.1"}, "neighbours": {"self": "42%", "squares": "19 47% (x15.5), 12 9% (x11.1), 6 3% (x1.1), 16 2% (x1.0), 15 17% (x0.7)", "hotspots": "19 x8.9 (cited by 5), 12 x5.1 (cited by 4)", "cited_by": "4 of 22"}}}
{"id": "23", "marker_genes": ["TRAC", "CD5L", "PTPRC", "CCR7", "IL7R", "MS4A1", "MARCO", "MZB1", "CD3D", "CD2", "TNFRSF13B", "CD79A", "SLAMF7", "CD247", "CD27", "CD3E"], "abundance": "major", "de_support": "moderate", "marker_specificity": {"TRAC": "highest", "CD5L": "top3", "PTPRC": "highest", "CCR7": "exclusive", "IL7R": "exclusive", "MS4A1": "exclusive", "MARCO": "top3", "MZB1": "exclusive", "CD3D": "exclusive", "CD2": "exclusive", "TNFRSF13B": "top3", "CD79A": "exclusive", "SLAMF7": "exclusive", "CD247": "exclusive", "CD27": "highest", "CD3E": "exclusive"}, "cartoagent": {"roi": {"glomeruli": "0.1% of mass, x0.1", "infiltrate": "40.0% of mass, x7.0"}, "neighbours": {"self": "73%", "squares": "15 59% (x2.1), 10 13% (x1.9), 0 6% (x1.2), 16 3% (x1.1), 9 4% (x0.9)", "hotspots": "none", "cited_by": "0 of 22"}}}

Instructions
1. Annotate every factor listed under "Factors to annotate" exactly once, using its id.
2. Use a candidate label when it fits. When none fits well, write a new, more accurate label in the same style and set in_candidate_set to false.
3. Compare factors with each other. When two factors share a biological identity, give them labels that state what distinguishes them (state, program, subtype or sample of origin), not identical labels.
4. A factor can be a program rather than a cell type (e.g. cell cycle, interferon response, hypoxia, stress). Choose the kind that best explains its marker genes.
5. If the marker genes do not support any coherent identity, use the label "Unresolved" with kind "unresolved" and low confidence. Do not guess.
6. confidence: "high" when several specific markers agree, "medium" when the call is likely but partly ambiguous, "low" otherwise.
7. alias: UpperCamelCase display name without spaces, at most 40 characters. Spell words out rather than abbreviating them (OvarianCarcinomaSERPINA5+ not OvCaSERPINA5, NaiveCentralMemoryT not NaiveCMT); keep gene symbols as written and only standard abbreviations (NK, DC, CD8, ECM).
8. alternatives: other interpretations the marker genes also support, best first, at most 3, each with its own kind, confidence and the marker genes that support it. List one whenever a second reading is genuinely plausible: the factor read as a transcriptional program instead of a cell type or vice versa (e.g. proliferating T cells vs a G2/M cell-cycle program), two cell types that share the factor, or a cell state vs its parent type. Leave the list empty when the call is unambiguous.
9. compartment of the label: "epithelial", "immune", "stromal" (fibroblasts, smooth muscle, pericytes, adipocytes, mesenchyme), "vascular" (blood and lymphatic endothelium), "neural" (neurons, glia), "malignant" (tumour cells), "program" (a program not tied to one compartment) or "other".
10. key_genes: the 3-6 marker genes that most support the label.
11. rationale: at most 200 characters naming the genes that drove the call.
12. in_candidate_set: true only if label is copied exactly from the candidate labels.
13. dataset_summary: 3-6 sentences on what these factors show about the dataset as a whole: the compartments and major populations represented, notable programs, sample- or tissue-specific factors, and factors that look technical or unresolved.

Return only the JSON object required by the schema.

Additional instructions (cartoagent; not part of cartloader's scheme)
14. Use only genes shown for that factor (marker_genes, markers_by_sample, cartoagent.decoded_markers) as key_genes and as alternative genes. Never cite a gene that is not in the evidence, and never claim that a canonical marker is expressed when it is absent from the gene panel.
15. Targeted panels miss many canonical markers. When the defining marker of a type is not on the panel (check the gene panel list), say so in the rationale and lower the confidence rather than inventing it.
16. The cartoagent evidence (roi, cell_context, neighbours) can support or contradict a reading, but marker genes decide the label; say in the rationale when it drove a choice between alternatives. The genes in cartoagent.cell_context belong to other layers' labels, not to the factor. A neighbour that many factors cite (cited_by) is common company, not evidence that the two factors form one structure.
Output: write only the JSON object required by the schema below to `results/xeniumranger.annotations.json` (UTF-8). Then run:
    cartoagent annotate apply results/xeniumranger.annotations.json

Response schema (JSON Schema):
```json
{
 "type": "object",
 "properties": {
  "dataset_summary": {
   "type": "string"
  },
  "annotations": {
   "type": "array",
   "items": {
    "type": "object",
    "properties": {
     "factor": {
      "type": "string"
     },
     "label": {
      "type": "string"
     },
     "alias": {
      "type": "string"
     },
     "kind": {
      "type": "string",
      "enum": [
       "cell_type",
       "program",
       "unresolved"
      ]
     },
     "compartment": {
      "type": "string",
      "enum": [
       "epithelial",
       "immune",
       "stromal",
       "vascular",
       "neural",
       "program",
       "other",
       "malignant"
      ]
     },
     "confidence": {
      "type": "string",
      "enum": [
       "high",
       "medium",
       "low"
      ]
     },
     "key_genes": {
      "type": "array",
      "items": {
       "type": "string"
      }
     },
     "alternatives": {
      "type": "array",
      "items": {
       "type": "object",
       "properties": {
        "label": {
         "type": "string"
        },
        "kind": {
         "type": "string",
         "enum": [
          "cell_type",
          "program"
         ]
        },
        "confidence": {
         "type": "string",
         "enum": [
          "high",
          "medium",
          "low"
         ]
        },
        "genes": {
         "type": "array",
         "items": {
          "type": "string"
         }
        }
       },
       "required": [
        "label",
        "kind",
        "confidence",
        "genes"
       ],
       "additionalProperties": false
      }
     },
     "rationale": {
      "type": "string"
     },
     "in_candidate_set": {
      "type": "boolean"
     }
    },
    "required": [
     "factor",
     "label",
     "alias",
     "kind",
     "compartment",
     "confidence",
     "key_genes",
     "alternatives",
     "rationale",
     "in_candidate_set"
    ],
    "additionalProperties": false
   }
  }
 },
 "required": [
  "dataset_summary",
  "annotations"
 ],
 "additionalProperties": false
}
```
