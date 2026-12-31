from io import BytesIO
from threading import Lock
from textwrap import fill

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from ui_localization import translate

COLORS = ["#177A6B", "#477EB4", "#D6A047", "#9275B8"]
RENDER_LOCK = Lock()


def format_value(value, unit=""):
    return "—" if value is None else f"{value:g}{unit}"


def chart_png(chart, offset=0, limit=20):
    from matplotlib.figure import Figure

    language = chart.get("language", "RU")
    rows = chart["rows"][offset:offset+limit]
    series = chart["columns"][1:]
    values = [value for row in chart["rows"] for value in row[1:] if value is not None]
    maximum = max([1, chart.get("maxValue") or 0, *values])
    height = max(3.2, 1.7 + len(rows) * (0.62 if len(series) > 1 else 0.38))
    with RENDER_LOCK:
        fig = Figure(figsize=(10.8, height), dpi=125, facecolor="white", layout="constrained")
        ax = fig.subplots()
        fig.suptitle(chart["title"], fontsize=16, fontweight="bold", color="#183C3B")
        if not rows:
            ax.set_axis_off()
            ax.text(.5, .5, translate("Нет данных за выбранный период", language), ha="center", va="center", fontsize=11, color="#637B7A")
        else:
            group_height = 0.75 / max(1, len(series))
            indices = list(range(len(rows)))
            for series_index, name in enumerate(series):
                positions = [index + (series_index - (len(series)-1)/2) * group_height for index in indices]
                series_values = [row[series_index+1] for row in rows]
                ax.barh(positions, [value or 0 for value in series_values], height=group_height*.85,
                         color=COLORS[series_index % len(COLORS)], label=name)
                for position, value in zip(positions, series_values):
                    ax.text((value or 0)+maximum*.018, position, format_value(value, chart.get("unit","")),
                            va="center", fontsize=8.5, color="#284746")
            ax.set_yticks(indices, [fill(str(row[0]), 38) for row in rows], fontsize=9)
            ax.invert_yaxis()
            ax.set_xlim(0, maximum*1.2)
            ax.set_axisbelow(True)
            ax.xaxis.grid(True, color="#E0E9E7")
            ax.tick_params(axis="x", labelsize=8, colors="#6B8280")
            ax.tick_params(axis="y", length=0)
            for edge in ("top", "right", "left"):
                ax.spines[edge].set_visible(False)
            ax.spines["bottom"].set_color("#D9E5E2")
            if len(series)>1:
                ax.legend(loc="lower center", bbox_to_anchor=(.5,1.02), ncol=min(len(series),4), frameon=False, fontsize=9)
            if len(chart["rows"])>limit:
                ax.set_xlabel(translate("Строки {0}–{1} из {2}", language, offset+1, min(offset+limit,len(chart["rows"])), len(chart["rows"])), fontsize=9)
        buffer = BytesIO()
        fig.savefig(buffer, format="png", dpi=125)
        fig.clear()
        return buffer.getvalue()


def matrix_png(matrix, row_offset=0, column_offset=0, limit=12):
    from matplotlib.figure import Figure

    language = matrix.get("language", "RU")
    rows = matrix["rows"][row_offset:row_offset+limit]
    columns = matrix["columns"][column_offset:column_offset+limit]
    counts = {(cell["rowId"], cell["columnId"]):cell["count"] for cell in matrix["cells"]}
    maximum = max([1,*counts.values()])
    with RENDER_LOCK:
        fig = Figure(figsize=(max(7,len(columns)*.68+3.0),max(4,len(rows)*.52+2.8)),dpi=125,
                     facecolor="white", layout="constrained")
        ax = fig.subplots()
        fig.suptitle(translate("Матрица взаимопосещений", language), fontsize=16, fontweight="bold", color="#183C3B")
        if not rows or not columns:
            ax.set_axis_off()
            ax.text(.5,.5,translate("Нет данных за выбранный период",language),ha="center",va="center",color="#637B7A")
        else:
            values = [[counts.get((row["id"],column["id"]),0) for column in columns] for row in rows]
            heatmap = ax.imshow(values, cmap="YlGn", vmin=0, vmax=maximum, aspect="auto")
            ax.set_xticks(range(len(columns)), [fill(column["label"],18) for column in columns], rotation=40, ha="right", fontsize=8)
            ax.set_yticks(range(len(rows)), [fill(row["label"],24) for row in rows], fontsize=8)
            ax.set_xlabel(translate("Посещённый преподаватель",language))
            ax.set_ylabel(translate("Наблюдатель",language))
            for y, row in enumerate(values):
                for x, value in enumerate(row):
                    ax.text(x,y,str(value),ha="center",va="center",fontsize=8,
                            color="white" if value>maximum*.6 else "#254541")
            fig.colorbar(heatmap, ax=ax, shrink=.75, label=translate("Посещения",language))
            ax.set_title(translate("Наблюдатели {0}–{1} из {2}; преподаватели {3}–{4} из {5}", language,
                                   row_offset+1, row_offset+len(rows), len(matrix["rows"]),
                                   column_offset+1, column_offset+len(columns), len(matrix["columns"])), fontsize=9)
        buffer=BytesIO()
        fig.savefig(buffer,format="png",dpi=125)
        fig.clear()
        return buffer.getvalue()


def workbook_bytes(headers, rows, language="RU"):
    workbook=Workbook(write_only=True)
    sheet=workbook.create_sheet(translate("Данные",language))
    sheet.freeze_panes="A2"
    sheet.column_dimensions["A"].width=42
    def safe_cell(value, header=False):
        cell=WriteOnlyCell(sheet,value=value)
        if isinstance(value,str):
            cell.data_type="s"
        if value is None:
            # Preserve explicit blank metric cells at the end of a row.
            cell.alignment=Alignment(horizontal="right")
        if header:
            cell.font=Font(bold=True,color="FFFFFF")
            cell.fill=PatternFill("solid",fgColor="183C3B")
            cell.alignment=Alignment(wrap_text=True,vertical="center")
        return cell
    sheet.append([safe_cell(value,True) for value in headers])
    for row in rows:
        sheet.append([safe_cell(value) for value in row])
    buffer=BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def chart_xlsx(chart):
    return workbook_bytes(chart["columns"], chart["rows"], chart.get("language","RU"))


def matrix_xlsx(matrix):
    counts={(cell["rowId"],cell["columnId"]):cell["count"] for cell in matrix["cells"]}
    rows=([row["label"],*[counts.get((row["id"],column["id"]),0) for column in matrix["columns"]]] for row in matrix["rows"])
    language = matrix.get("language","RU")
    return workbook_bytes([translate("Наблюдатель / посещённый",language),*[column["label"] for column in matrix["columns"]]],rows,language)


def followups_xlsx(rows, language="RU"):
    return workbook_bytes([translate(label,language) for label in ("Номер","Дата","Посещённый преподаватель","Наблюдатель","Подразделение","Тема","Заключение")],
                          ([row["number"],row["observationDate"].date().isoformat() if row.get("observationDate") else None,
                            row.get("teacher"),row.get("observer"),row.get("department"),row.get("lessonTopic"),row.get("conclusion")]
                           for row in rows),language)
