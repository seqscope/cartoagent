# Compare three models of one kidney section

> Use this dataset: s3://cartostore/data/batch=2026_05/xenium-geo-public-dataset-collection/xenium-human-kidney-igan-bull2024-20260615-sc/catalog.yaml
>
> It has five projections: Xenium Ranger (from its cell segmentation), an snRNA-seq projection, and three LDA fits (t12-f10, t12-f24, t12-f48). Compare three of them, t12-f48 (FICTURE2 LDA, 48 factors), the snRNA-seq projection and Xenium Ranger, in two regions: (a) the glomeruli and (b) the immune infiltrate in the middle of the section.
>
> For each region separately, compare objectively:
> (i) how well each model characterizes the key cell types and gene programs;
> (ii) how similar or different the models' pixel-level labels are;
> (iii) the advantages and disadvantages of each model for glomerular and immune cell types and programs.
> If there is a clear winner, say so; if not, describe the quantitative evaluation in detail.
>
> Don't rely on the factor and cluster names stored with the dataset; they may be outdated. Name every label of each model from its genes.
>
> For each region, show dot plots of marker genes by label, crosstabs of t12-f48 against each of the other two models, and Sankey flows between the three models. Put the factor or cluster number on every label.
