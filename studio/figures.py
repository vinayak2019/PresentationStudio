"""Data-based figures generated from validated values; never accept a client-generated preview."""
import base64, csv, io, math, json, threading
from functools import lru_cache

FIGURE_TYPES=("table","chart","molecule")
LOCK=threading.RLock()

def short(x,n=100):
    if not isinstance(x,(str,int,float)):raise ValueError("Invalid figure text")
    return str(x).strip().replace("\n"," ").replace("\r"," ")[:n]

def sanitize(e):
    t=e["type"]; out={"caption":short(e.get("caption",""),220),"source":short(e.get("source",""),240)}
    if t=="table":
        rows=e.get("rows")
        if not isinstance(rows,list) or not 1<=len(rows)<=13:raise ValueError("Tables support up to 12 data rows plus a header.")
        if not isinstance(rows[0],list) or not 1<=len(rows[0])<=8:raise ValueError("Tables support 1–8 columns.")
        if any(not isinstance(row,list) or len(row)!=len(rows[0]) for row in rows):raise ValueError("Table rows must have the same number of columns.")
        out["rows"]=[[short(x,80) for x in row] for row in rows]
    elif t=="chart":
        kind=e.get("kind","scatter")
        if kind not in ("line","scatter","bar"):raise ValueError("Unsupported chart")
        pairs=e.get("pairs")
        if not isinstance(pairs,list) or not 1<=len(pairs)<=1000 or kind=="bar" and len(pairs)>30:raise ValueError("Use 1–1000 points (up to 30 bars).")
        def num(x):
            n=float(x)
            if not math.isfinite(n) or abs(n)>1e100:raise ValueError("Chart data must be finite numeric values.")
            return n
        try:out["pairs"]=[[short(pair[0],50) if kind=="bar" else num(pair[0]),num(pair[1])] for pair in pairs if isinstance(pair,list) and len(pair)==2]
        except (ValueError,TypeError,OverflowError):raise ValueError("Chart values must be numeric (except bar labels).")
        if len(out["pairs"])!=len(pairs):raise ValueError("Invalid chart data.")
        out.update(kind=kind,xlabel=short(e.get("xlabel","X"),80),ylabel=short(e.get("ylabel","Y"),80),title=short(e.get("title",""),120))
    elif t=="molecule":
        smiles=e.get("smiles","")
        if not isinstance(smiles,str) or not 1<=len(smiles.strip())<=350 or any(c.isspace() for c in smiles.strip()):raise ValueError("Enter a valid SMILES or reaction SMILES (up to 350 characters).")
        out["smiles"]=smiles.strip()
        # Validate chemistry on server, never accept a client-provided image.
        chemical_png(out["smiles"])
    else:raise ValueError("Unknown data figure")
    return out

@lru_cache(maxsize=64)
def chemical_png(smiles):
    from rdkit import Chem
    from rdkit.Chem import rdChemReactions
    from rdkit.Chem.Draw import rdMolDraw2D
    try:
        with LOCK:
            drawer=rdMolDraw2D.MolDraw2DCairo(1200,650)
            drawer.drawOptions().padding=.07
            if ">" in smiles:
                rxn=rdChemReactions.ReactionFromSmarts(smiles,useSmiles=True)
                if not rxn or not rxn.GetNumReactantTemplates() or not rxn.GetNumProductTemplates():raise ValueError()
                if sum(m.GetNumAtoms() for m in list(rxn.GetReactants())+list(rxn.GetProducts()))>180:raise ValueError()
                drawer.DrawReaction(rxn)
            else:
                m=Chem.MolFromSmiles(smiles)
                if not m or m.GetNumAtoms()>150:raise ValueError()
                rdMolDraw2D.PrepareAndDrawMolecule(drawer,m)
            drawer.FinishDrawing()
            return bytes(drawer.GetDrawingText())
    except Exception as ex:raise ValueError("Could not draw this SMILES/reaction. Check the structure and size.") from ex

@lru_cache(maxsize=80)
def plot_png(encoded):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    spec=json.loads(encoded)
    with LOCK:
        fig=Figure(figsize=(8,4.6),dpi=160,facecolor="white");FigureCanvasAgg(fig)
        ax=fig.add_subplot()
        if spec["type"]=="chart":
            x,y=zip(*spec["pairs"]); kind=spec["kind"]
            if kind=="line":ax.plot(x,y,color="#55418f",marker="o",markersize=3,linewidth=1.65)
            elif kind=="scatter":ax.scatter(x,y,color="#55418f",s=16)
            else:ax.bar(x,y,color="#6650a4");ax.tick_params(axis="x",labelrotation=30)
            ax.set(xlabel=spec["xlabel"],ylabel=spec["ylabel"],title=spec["title"])
            ax.spines[["top","right"]].set_visible(False);ax.grid(axis="y",alpha=.18)
        else:
            ax.axis("off")
            rows=spec["rows"]; wrap=lambda x: "\n".join(__import__("textwrap").wrap(x,width=max(12,80//len(rows[0])))[:3])
            body=[[wrap(x) for x in r] for r in rows[1:]]
            if not body:body=[[""]*len(rows[0])]
            tab=ax.table(cellText=body,colLabels=[wrap(x) for x in rows[0]],loc="center",cellLoc="left",colLoc="left",bbox=[0,0,1,1])
            tab.auto_set_font_size(False);tab.set_fontsize(min(11,max(6,90/(len(rows)+len(rows[0])))))
            for (r,c),cell in tab.get_celld().items():
                cell.set_edgecolor("#d4d0de");cell.set_linewidth(.7)
                cell.set_facecolor("#51437b" if r==0 else ("#f5f3fa" if r%2==0 else "#ffffff"))
                if r==0:cell.set_text_props(color="white",weight="bold")
        fig.tight_layout(pad=1)
        out=io.BytesIO();fig.savefig(out,format="png",dpi=160);fig.clear()
        return out.getvalue()

def figure_png(e):
    if e["type"]=="molecule":return chemical_png(e["smiles"])
    keys=("type","rows") if e["type"]=="table" else ("type","pairs","kind","xlabel","ylabel","title")
    return plot_png(json.dumps({k:e[k] for k in keys},sort_keys=True,separators=(",",":")))

def editor_doc(doc):
    """Attach server-generated previews for browser only. Schema discards them on save."""
    import copy
    result=copy.deepcopy(doc)
    for pg in result["pages"]:
        for e in pg["items"]:
            if e["type"] in FIGURE_TYPES:e["preview"]="data:image/png;base64,"+base64.b64encode(figure_png(e)).decode()
    return result

def read_data(raw,name):
    if len(raw)>2_000_000:raise ValueError("Data file exceeds 2 MB.")
    if name.lower().endswith(".csv"):
        text=raw.decode("utf-8-sig")
        rows=[]
        for row in csv.reader(io.StringIO(text)):
            if len(rows)>=1001:raise ValueError("Data file exceeds 1,000 data rows.")
            rows.append(row)
    elif name.lower().endswith(".xlsx"):
        import zipfile
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if sum(i.file_size for i in z.infolist())>20_000_000:raise ValueError("Expanded workbook exceeds 20 MB.")
        from openpyxl import load_workbook
        book=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
        try:
            ws=book.worksheets[0]
            if (ws.max_row or 0)>1001 or (ws.max_column or 0)>16:raise ValueError("First worksheet exceeds 1,000 rows or 16 columns.")
            rows=[[v if v is not None else "" for v in r] for r in ws.iter_rows(max_row=min(ws.max_row or 1001,1001),max_col=min(ws.max_column or 16,16),values_only=True)]
        finally: book.close()
    else:raise ValueError("Select CSV or XLSX.")
    if not rows or not rows[0] or len(rows[0])>16 or any(len(x)!=len(rows[0]) for x in rows):raise ValueError("Use a rectangular data file with 1–16 columns and headers.")
    if any(len(str(v))>100 for row in rows for v in row):raise ValueError("Data cells must be short values, not paragraphs.")
    return [[str(v) if v is not None else "" for v in row] for row in rows]
