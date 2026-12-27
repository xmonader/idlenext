"""Symbol browser for navigating code structure."""

import ast
import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable, List, Dict
from dataclasses import dataclass

from idlenext.ui import design
from idlenext.ui.icons import badge_image


@dataclass
class Symbol:
    """Represents a code symbol (class, function, etc.)."""
    name: str
    type: str  # 'class', 'function', 'method', 'variable', 'import'
    line: int
    end_line: int
    column: int
    parent: Optional[str] = None
    signature: str = ""
    docstring: str = ""
    children: List["Symbol"] = None

    def __post_init__(self):
        if self.children is None:
            self.children = []

    def descendants(self) -> List["Symbol"]:
        """All nested symbols (members, nested classes and their members)."""
        out: List["Symbol"] = []
        for child in self.children:
            out.append(child)
            out.extend(child.descendants())
        return out

    @property
    def icon(self) -> str:
        """Get icon for symbol type."""
        icons = {
            'class': 'C',
            'function': 'f',
            'method': 'm',
            'variable': 'v',
            'constant': 'K',
            'import': 'I',
            'module': 'M',
        }
        return icons.get(self.type, '?')


class SymbolExtractor(ast.NodeVisitor):
    """Extract symbols from Python source code using AST."""

    def __init__(self):
        self.symbols: List[Symbol] = []
        self._current_class: Optional[str] = None
        self._source_lines: List[str] = []
        self.last_error: Optional[Exception] = None

    def extract(self, source: str) -> List[Symbol]:
        """Extract symbols from source code.

        Args:
            source: Python source code

        Returns:
            List of Symbol objects
        """
        self.symbols = []
        self._current_class = None
        self._source_lines = source.split('\n')

        tree, self.last_error = self._parse_tolerant(source)
        if tree is not None:
            try:
                self.visit(tree)
            except RecursionError as e:
                self.last_error = e

        return self.symbols

    @staticmethod
    def _parse_tolerant(source: str):
        """Parse source; on SyntaxError blank the offending line and retry.

        Returns (tree or None, first error or None) so that a half-typed line
        does not blank the whole outline.
        """
        lines = source.split('\n')
        first_error = None
        for _ in range(25):
            try:
                return ast.parse('\n'.join(lines)), first_error
            except SyntaxError as e:
                first_error = first_error or e
                idx = (e.lineno or 0) - 1
                if not 0 <= idx < len(lines) or not lines[idx].strip():
                    break
                lines[idx] = ''
            except (ValueError, RecursionError, MemoryError) as e:
                first_error = first_error or e
                break
        return None, first_error

    def _get_docstring(self, node) -> str:
        """Extract docstring from a node."""
        try:
            return ast.get_docstring(node) or ""
        except Exception:
            return ""

    def _get_signature(self, node: ast.FunctionDef) -> str:
        """Get function signature."""
        args = []

        def fmt(arg: ast.arg) -> str:
            if arg.annotation:
                return f"{arg.arg}: {ast.unparse(arg.annotation)}"
            return arg.arg

        # Positional-only, regular args
        args.extend(fmt(a) for a in node.args.posonlyargs)
        if node.args.posonlyargs:
            args.append("/")
        args.extend(fmt(a) for a in node.args.args)

        # *args / bare * before keyword-only args
        if node.args.vararg:
            args.append(f"*{fmt(node.args.vararg)}")
        elif node.args.kwonlyargs:
            args.append("*")
        args.extend(fmt(a) for a in node.args.kwonlyargs)

        # **kwargs
        if node.args.kwarg:
            args.append(f"**{fmt(node.args.kwarg)}")

        sig = f"({', '.join(args)})"

        # Return type
        if node.returns:
            sig += f" -> {ast.unparse(node.returns)}"

        return sig

    def _char_col(self, node) -> int:
        """Character column of a node (ast gives a UTF-8 byte offset)."""
        offset = node.col_offset
        idx = node.lineno - 1
        if 0 <= idx < len(self._source_lines):
            raw = self._source_lines[idx].encode('utf-8')
            return len(raw[:offset].decode('utf-8', errors='ignore'))
        return offset

    def _get_end_line(self, node) -> int:
        """Get end line of a node."""
        if hasattr(node, 'end_lineno') and node.end_lineno:
            return node.end_lineno
        return node.lineno

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        """Visit class definition."""
        self.symbols.append(self._class_symbol(node, None))

    def _class_symbol(self, node: ast.ClassDef, parent: Optional[str]) -> Symbol:
        """Build a class Symbol with its methods, variables and nested classes."""
        bases = [ast.unparse(b) for b in node.bases]
        signature = f"({', '.join(bases)})" if bases else ""

        symbol = Symbol(
            name=node.name,
            type='class',
            line=node.lineno,
            end_line=self._get_end_line(node),
            column=self._char_col(node),
            parent=parent,
            signature=signature,
            docstring=self._get_docstring(node),
        )

        # Visit children (methods)
        old_class = self._current_class
        self._current_class = node.name

        for child in node.body:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                method = Symbol(
                    name=child.name,
                    type='method',
                    line=child.lineno,
                    end_line=self._get_end_line(child),
                    column=self._char_col(child),
                    parent=node.name,
                    signature=self._get_signature(child),
                    docstring=self._get_docstring(child),
                )
                symbol.children.append(method)
            elif isinstance(child, ast.ClassDef):
                symbol.children.append(self._class_symbol(child, node.name))
            elif isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
                symbol.children.append(Symbol(
                    name=child.target.id,
                    type='variable',
                    line=child.lineno,
                    end_line=self._get_end_line(child),
                    column=self._char_col(child),
                    parent=node.name,
                ))
            elif isinstance(child, ast.Assign):
                # Class variable
                for target in child.targets:
                    if isinstance(target, ast.Name):
                        var = Symbol(
                            name=target.id,
                            type='variable',
                            line=child.lineno,
                            end_line=self._get_end_line(child),
                            column=self._char_col(child),
                            parent=node.name,
                        )
                        symbol.children.append(var)

        self._current_class = old_class
        return symbol

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        """Visit function definition."""
        # Skip if inside a class (handled by visit_ClassDef)
        if self._current_class:
            return

        symbol = Symbol(
            name=node.name,
            type='function',
            line=node.lineno,
            end_line=self._get_end_line(node),
            column=self._char_col(node),
            signature=self._get_signature(node),
            docstring=self._get_docstring(node),
        )
        self.symbols.append(symbol)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Import(self, node: ast.Import) -> None:
        """Visit import statement."""
        for alias in node.names:
            name = alias.asname or alias.name
            symbol = Symbol(
                name=name,
                type='import',
                line=node.lineno,
                end_line=node.lineno,
                column=self._char_col(node),
            )
            self.symbols.append(symbol)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        """Visit from...import statement."""
        module = node.module or ""
        for alias in node.names:
            name = alias.asname or alias.name
            symbol = Symbol(
                name=f"{name} (from {module})" if module else name,
                type='import',
                line=node.lineno,
                end_line=node.lineno,
                column=self._char_col(node),
            )
            self.symbols.append(symbol)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        """Visit annotated assignment (module-level variables)."""
        if self._current_class or not isinstance(node.target, ast.Name):
            return
        self.symbols.append(Symbol(
            name=node.target.id,
            type='constant' if node.target.id.isupper() else 'variable',
            line=node.lineno,
            end_line=self._get_end_line(node),
            column=self._char_col(node),
        ))

    def visit_Assign(self, node: ast.Assign) -> None:
        """Visit assignment (module-level variables)."""
        if self._current_class:
            return

        for target in node.targets:
            if isinstance(target, ast.Name):
                # Check if it's a constant (ALL_CAPS)
                is_constant = target.id.isupper()
                symbol = Symbol(
                    name=target.id,
                    type='constant' if is_constant else 'variable',
                    line=node.lineno,
                    end_line=self._get_end_line(node),
                    column=self._char_col(node),
                )
                self.symbols.append(symbol)


_BADGE_TOKEN = {"function": "symbol_function", "class": "symbol_class",
                "method": "symbol_method", "variable": "symbol_variable",
                "constant": "warning", "import": "text_muted", "module": "text_muted"}
_PLACEHOLDER = "Filter symbols"
_SLOT = 16  # px per indent level / disclosure arrow slot


def _ellipsize(font, text: str, px: int) -> str:
    """Longest prefix of ``text`` (plus an ellipsis) that fits in ``px`` pixels."""
    if px <= 0:
        return ""
    if font.measure(text) <= px:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.measure(text[:mid] + "…") <= px:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…" if lo else "…"


@dataclass
class _Row:
    key: str
    symbol: Optional[Symbol]
    depth: int
    label: str = ""          # section rows only
    expandable: bool = False
    muted: bool = False
    default_open: bool = True


class SymbolBrowser(ttk.Frame):
    """Outline view: coloured kind badges, name, muted signature."""

    def __init__(self, parent, on_symbol_select: Optional[Callable[[int, int], None]] = None,
                 **kwargs):
        """Initialize the symbol browser.

        Args:
            parent: Parent widget
            on_symbol_select: Callback (line, column) when symbol is selected
        """
        kwargs.setdefault("style", "Sidebar.TFrame")
        super().__init__(parent, **kwargs)

        self._on_symbol_select = on_symbol_select
        self._symbols: List[Symbol] = []
        self._empty_message = ""
        self._extractor = SymbolExtractor()
        self._node_to_symbol: Dict[str, Symbol] = {}  # row id -> Symbol (visible rows)
        self._rows: List[_Row] = []
        self._open: Dict[str, bool] = {}
        self._selected_key: Optional[str] = None
        self._hover_row: Optional[int] = None
        self._filter_text = ""
        self._placeholder_on = False
        self._entry_focused = False
        self._render_width = 0
        self._resize_job: Optional[str] = None

        self._create_widgets()
        self._bind_events()
        self._apply_colors()
        self._toplevel = self.winfo_toplevel()
        self._appearance_bind = self._toplevel.bind(
            design.APPEARANCE_EVENT, self._on_appearance_changed, add="+")
        self.bind("<Destroy>", self._on_destroy, add="+")

    # --- construction -------------------------------------------------------

    def _create_widgets(self) -> None:
        header = ttk.Frame(self, style="Sidebar.TFrame", height=design.header_height(self))
        header.pack_propagate(False)
        header.pack(fill="x", padx=design.SP_3)
        ttk.Label(header, text="Outline", style="SidebarHeading.TLabel").pack(side="left")

        # Filter field: 1px border frame (accent on focus) around a flat entry
        self.filter_border = tk.Frame(self, bd=0, highlightthickness=0)
        self.filter_border.pack(fill="x", padx=design.SP_3, pady=(0, design.SP_2))
        self.filter_box = tk.Frame(self.filter_border, bd=0, highlightthickness=0)
        self.filter_box.pack(fill="x", padx=1, pady=1)
        self.filter_var = tk.StringVar(master=self)
        self._entry_var = tk.StringVar(master=self)
        self.filter_entry = tk.Entry(self.filter_box, textvariable=self._entry_var, bd=0,
                                     relief="flat", highlightthickness=0, takefocus=True)
        self.filter_entry.pack(side="left", fill="x", expand=True,
                               padx=(design.SP_2, 0), pady=4)
        self.clear_button = tk.Label(self.filter_box, text="×", cursor="hand2", bd=0,
                                     padx=design.SP_2)
        self._sync_entry()

        # Symbol list
        body = ttk.Frame(self, style="Sidebar.TFrame")
        body.pack(fill="both", expand=True)
        self.text = tk.Text(body, width=1, height=1, wrap="none", bd=0, relief="flat", highlightthickness=0,
                            cursor="arrow", state="disabled", exportselection=False,
                            padx=design.SP_1, pady=0, spacing1=4, spacing3=4,
                            insertwidth=0, takefocus=True, undo=False)
        self.text.pack(side="left", fill="both", expand=True)
        self.scrollbar = ttk.Scrollbar(body, orient="vertical", command=self.text.yview)
        self.scrollbar.pack(side="right", fill="y")
        self.text.configure(yscrollcommand=self._on_yscroll)
        self.empty_label = tk.Label(self.text, text="No symbols", bd=0,
                                    wraplength=180, justify="center")

    def _on_yscroll(self, lo: str, hi: str) -> None:
        """Drive the scrollbar; hide it while every row fits."""
        self.scrollbar.set(lo, hi)
        if float(lo) <= 0.0 and float(hi) >= 1.0:
            self.scrollbar.pack_forget()
        elif not self.scrollbar.winfo_manager():
            self.scrollbar.pack(side="right", fill="y", before=self.text)

    def _bind_events(self) -> None:
        self.text.bind("<Button-1>", self._on_click)
        self.text.bind("<Double-1>", self._on_double_click)
        for seq in ("<B1-Motion>", "<Double-B1-Motion>", "<Triple-1>", "<Shift-Button-1>"):
            self.text.bind(seq, lambda e: "break")
        self.text.bind("<Motion>", self._on_motion)
        self.text.bind("<Leave>", lambda e: self._set_hover(None))
        self.text.bind("<Return>", self._on_return)
        self.text.bind("<Up>", lambda e: self._move_selection(-1))
        self.text.bind("<Down>", lambda e: self._move_selection(1))
        self.text.bind("<Left>", lambda e: self._set_expanded_selected(False))
        self.text.bind("<Right>", lambda e: self._set_expanded_selected(True))
        self.text.bind("<Configure>", self._on_configure)
        self.filter_var.trace_add("write", lambda *a: self._on_filter_var())
        self._entry_var.trace_add("write", lambda *a: self._on_entry_var())
        self.filter_entry.bind("<FocusIn>", self._on_filter_focus_in)
        self.filter_entry.bind("<FocusOut>", self._on_filter_focus_out)
        self.filter_entry.bind("<Escape>", lambda e: self._clear_filter())
        self.filter_entry.bind("<Down>", lambda e: (self.text.focus_set(), "break")[1])
        self.clear_button.bind("<Button-1>", lambda e: self._clear_filter())

    # --- theming ------------------------------------------------------------

    def _apply_colors(self) -> None:
        t = design.current(self)
        self._tokens = t
        ui, ui_med = design.font(self, "ui"), design.font(self, "ui_medium")
        bg = t["sidebar_bg"]
        self.text.configure(background=bg, foreground=t["text"], font=ui,
                            selectbackground=bg, selectforeground=t["text"],
                            tabs=(_SLOT,))
        # Tag creation order is priority order: row backgrounds first, content after.
        self.text.tag_configure("hover", background=t["hover_bg"])
        self.text.tag_configure("selected", background=t["selection_bg"])
        self.text.tag_configure("arrow", foreground=t["text_muted"])
        self.text.tag_configure("name", foreground=t["text"], font=ui)
        self.text.tag_configure("sig", foreground=t["text_muted"], font=ui)
        self.text.tag_configure("muted", foreground=t["text_muted"], font=ui)
        self.text.tag_configure("section", foreground=t["text_muted"], font=ui_med)
        self._badges = {kind: badge_image(self, kind, t[token])
                        for kind, token in _BADGE_TOKEN.items()}
        self.empty_label.configure(background=bg, foreground=t["text_muted"], font=ui)
        self.clear_button.configure(background=t["input_bg"], foreground=t["text_muted"],
                                    font=ui)
        self.filter_box.configure(background=t["input_bg"])
        self.filter_entry.configure(background=t["input_bg"], font=ui,
                                    insertbackground=t["text"],
                                    selectbackground=t["selection_bg"],
                                    selectforeground=t["selection_fg"],
                                    disabledbackground=t["input_bg"])
        self._paint_filter_state()
        self._render()

    def _paint_filter_state(self) -> None:
        t = self._tokens
        self.filter_border.configure(
            background=t["accent"] if self._entry_focused else t["border"])
        self.filter_entry.configure(
            foreground=t["text_muted"] if self._placeholder_on else t["text"])

    def _on_appearance_changed(self, event=None) -> None:
        try:
            if self.winfo_exists():
                self._apply_colors()
        except tk.TclError:
            pass

    def _on_destroy(self, event) -> None:
        if event.widget is self:
            if self._resize_job:
                try:
                    self.after_cancel(self._resize_job)
                except tk.TclError:
                    pass
            try:
                self._toplevel.unbind(design.APPEARANCE_EVENT, self._appearance_bind)
            except (tk.TclError, AttributeError):
                pass

    # --- filter field -------------------------------------------------------

    def _sync_entry(self) -> None:
        """Make the entry mirror ``filter_var`` (or the placeholder when idle)."""
        text = self.filter_var.get()
        if not text and not self._entry_focused:
            self._placeholder_on = True
            self._entry_var.set(_PLACEHOLDER)
        else:
            self._placeholder_on = False
            if self._entry_var.get() != text:
                self._entry_var.set(text)
        if text:
            self.clear_button.pack(side="right")
        else:
            self.clear_button.pack_forget()
        if hasattr(self, "_tokens"):
            self._paint_filter_state()

    def _on_entry_var(self) -> None:
        if self._placeholder_on:
            return
        if self.filter_var.get() != self._entry_var.get():
            self.filter_var.set(self._entry_var.get())

    def _on_filter_var(self) -> None:
        self._sync_entry()
        self._filter_symbols()

    def _on_filter_focus_in(self, event=None) -> None:
        self._entry_focused = True
        if self._placeholder_on:
            self._placeholder_on = False
            self._entry_var.set("")
        self._paint_filter_state()

    def _on_filter_focus_out(self, event=None) -> None:
        self._entry_focused = False
        if not self.filter_var.get():
            self._placeholder_on = True
            self._entry_var.set(_PLACEHOLDER)
        self.filter_border.configure(background=self._tokens["border"])
        self.filter_entry.configure(
            foreground=self._tokens["text_muted"] if self._placeholder_on
            else self._tokens["text"])

    def _clear_filter(self) -> str:
        self.filter_var.set("")
        return "break"

    # --- model --------------------------------------------------------------

    def update_symbols(self, source: str) -> None:
        """Update symbols from source code.

        Args:
            source: Python source code
        """
        self._empty_message = ""
        self._symbols = self._extractor.extract(source)
        self._populate_tree(self.filter_var.get())

    @staticmethod
    def _matches(symbol: Symbol, needle: str) -> bool:
        return needle in symbol.name.lower() or any(
            needle in d.name.lower() for d in symbol.descendants())

    def _populate_tree(self, filter_text: str = "") -> None:
        """Rebuild the visible row model from the symbols and filter."""
        needle = filter_text.lower()
        self._filter_text = needle
        rows: List[_Row] = []

        def add(symbol: Symbol, depth: int, parent_key: str) -> None:
            key = f"{parent_key}/{symbol.type}:{symbol.name}:{symbol.line}"
            kids = [c for c in symbol.children if not needle or self._matches(c, needle)]
            rows.append(_Row(key, symbol, depth, expandable=bool(kids)))
            if kids and self._open.get(key, True):
                for child in kids:
                    add(child, depth + 1, key)

        imports = [s for s in self._symbols if s.type == "import"]
        if imports and not needle:
            rows.append(_Row("section:imports", None, 0, label=f"Imports  {len(imports)}",
                             expandable=True, muted=True, default_open=False))
            if self._open.get("section:imports", False):
                for s in imports:
                    rows.append(_Row(f"import:{s.name}:{s.line}", s, 1, muted=True))

        for kind in ("constant", "variable", "function", "class"):
            if needle and kind == "variable":
                continue  # module variables are hidden while filtering
            for s in self._symbols:
                if s.type == kind and (not needle or self._matches(s, needle)):
                    add(s, 0, "")
        self._rows = rows
        self._render()

    # --- rendering ----------------------------------------------------------

    def _on_configure(self, event) -> None:
        if event.width != self._render_width and self._rows:
            if self._resize_job:
                self.after_cancel(self._resize_job)
            self._resize_job = self.after(30, self._render)

    def _render(self) -> None:
        self._resize_job = None
        text = self.text
        ui = design.font(self, "ui")
        top = text.yview()[0]
        width = text.winfo_width()
        self._render_width = width
        # winfo_width is 1 before the first layout: fall back to a sane width
        avail_total = (width if width > 1 else 220) - 2 * design.SP_1 - 6

        text.configure(state="normal")
        text.delete("1.0", "end")
        self._node_to_symbol.clear()
        badge_w = self._badges["function"].width()
        space = ui.measure(" ")
        for i, row in enumerate(self._rows):
            self._node_to_symbol_add(i, row)
            prefix_w = (row.depth + 1) * _SLOT
            chunks = []
            if row.depth:
                chunks.append(("\t" * row.depth, ()))
            if row.expandable:
                is_open = self._open.get(row.key, row.default_open)
                chunks.append(("▾" if is_open else "▸", ("arrow",)))
            chunks.append(("\t", ()))
            if row.symbol is None:
                chunks.append((_ellipsize(ui, row.label, avail_total - prefix_w),
                               ("section",)))
            else:
                sym = row.symbol
                kind = sym.type if sym.type in _BADGE_TOKEN else "variable"
                chunks.append((kind, "badge"))
                avail = avail_total - prefix_w - badge_w - space
                name = _ellipsize(ui, sym.name, avail)
                rest = avail - ui.measure(name) - space
                sig = ""
                # class bases are noise in the outline; only callables get a signature
                if (sym.signature and sym.type != "class"
                        and name == sym.name and rest > 3 * space):
                    sig = _ellipsize(ui, sym.signature, rest)
                chunks.append((" ", ()))
                chunks.append((name, ("muted",) if row.muted else ("name",)))
                if sig:
                    chunks.append((sig, ("sig",)))
            for chunk, tags in chunks:
                if tags == "badge":
                    text.image_create("end", image=self._badges[chunk], align="center")
                else:
                    text.insert("end", chunk, tags)
            if i < len(self._rows) - 1:
                text.insert("end", "\n")
        text.configure(state="disabled")
        self._hover_row = None
        self._apply_selection()
        text.yview_moveto(top)

        if self._rows:
            self.empty_label.place_forget()
        else:
            self.empty_label.configure(
                text=self._empty_message
                or ("No matching symbols" if self._filter_text else "No symbols"))
            self.empty_label.place(relx=0.5, rely=0.3, anchor="center")

    def _node_to_symbol_add(self, index: int, row: _Row) -> None:
        if row.symbol is not None:
            self._node_to_symbol[str(index)] = row.symbol

    def _row_index(self, key: Optional[str]) -> Optional[int]:
        if key is None:
            return None
        return next((i for i, r in enumerate(self._rows) if r.key == key), None)

    def _apply_selection(self) -> None:
        self.text.tag_remove("selected", "1.0", "end")
        idx = self._row_index(self._selected_key)
        if idx is not None:
            self.text.tag_add("selected", f"{idx + 1}.0", f"{idx + 1}.end+1c")

    def _set_hover(self, idx: Optional[int]) -> None:
        if idx == self._hover_row:
            return
        self.text.tag_remove("hover", "1.0", "end")
        self._hover_row = idx
        if idx is not None:
            self.text.tag_add("hover", f"{idx + 1}.0", f"{idx + 1}.end+1c")

    def _row_at(self, event) -> Optional[int]:
        idx = int(self.text.index(f"@0,{event.y}").split(".")[0]) - 1
        if not 0 <= idx < len(self._rows):
            return None
        info = self.text.dlineinfo(f"{idx + 1}.0")
        if info is None or event.y > info[1] + info[3]:
            return None  # blank area below the last row
        return idx

    # --- interaction --------------------------------------------------------

    def _on_motion(self, event) -> None:
        self._set_hover(self._row_at(event))

    def _on_click(self, event) -> str:
        self.text.focus_set()
        idx = self._row_at(event)
        if idx is None:
            return "break"
        row = self._rows[idx]
        self._selected_key = row.key
        if row.expandable and (row.symbol is None
                               or event.x < (row.depth + 1) * _SLOT + design.SP_1 + 4):
            self._toggle(row)
        else:
            self._apply_selection()
        return "break"

    def _toggle(self, row: _Row, expand: Optional[bool] = None) -> None:
        cur = self._open.get(row.key, row.default_open)
        self._open[row.key] = (not cur) if expand is None else expand
        self._populate_tree(self.filter_var.get())

    def _on_double_click(self, event) -> str:
        idx = self._row_at(event)
        if idx is not None and self._rows[idx].symbol is not None:
            self._selected_key = self._rows[idx].key
            self._navigate_to_selected()
        return "break"

    def _on_return(self, event) -> str:
        self._navigate_to_selected()
        return "break"

    def _move_selection(self, delta: int) -> str:
        if not self._rows:
            return "break"
        idx = self._row_index(self._selected_key)
        idx = 0 if idx is None else max(0, min(len(self._rows) - 1, idx + delta))
        self._selected_key = self._rows[idx].key
        self._apply_selection()
        self.text.see(f"{idx + 1}.0")
        return "break"

    def _set_expanded_selected(self, expand: bool) -> str:
        idx = self._row_index(self._selected_key)
        if idx is not None and self._rows[idx].expandable:
            self._toggle(self._rows[idx], expand)
        return "break"

    def _filter_symbols(self) -> None:
        """Filter symbols based on filter text."""
        self._populate_tree(self.filter_var.get())

    @property
    def selected_symbol(self) -> Optional[Symbol]:
        idx = self._row_index(self._selected_key)
        return self._rows[idx].symbol if idx is not None else None

    def _navigate_to_selected(self) -> None:
        """Navigate to the selected symbol."""
        symbol = self.selected_symbol
        if symbol and self._on_symbol_select:
            self._on_symbol_select(symbol.line, symbol.column + 1)

    def get_symbol_at_line(self, line: int) -> Optional[Symbol]:
        """Get the symbol containing the given line.

        Args:
            line: Line number

        Returns:
            Symbol or None
        """
        for symbol in self._symbols:
            if symbol.line <= line <= symbol.end_line:
                # Most specific (deepest) containing symbol wins
                for child in symbol.children:
                    if child.line <= line <= child.end_line:
                        return self._deepest_at(child, line)
                return symbol
        return None

    @staticmethod
    def _deepest_at(symbol: Symbol, line: int) -> Symbol:
        for child in symbol.children:
            if child.line <= line <= child.end_line:
                return SymbolBrowser._deepest_at(child, line)
        return symbol

    def _row_of(self, symbol: Symbol) -> Optional[int]:
        return next((i for i, r in enumerate(self._rows) if r.symbol is symbol), None)

    def select_symbol_at_line(self, line: int) -> None:
        """Highlight the symbol containing ``line`` (the cursor's current symbol).

        Args:
            line: Line number
        """
        symbol = self.get_symbol_at_line(line)
        if not symbol:
            return
        idx = self._row_of(symbol)
        while idx is None:
            # Possibly hidden inside collapsed classes: open ancestors level by level
            closed = [r for r in self._rows
                      if r.symbol is not None and r.expandable
                      and not self._open.get(r.key, True)
                      and symbol in r.symbol.descendants()]
            if not closed:
                return
            for r in closed:
                self._open[r.key] = True
            self._populate_tree(self.filter_var.get())
            idx = self._row_of(symbol)
        key = self._rows[idx].key
        if key != self._selected_key:
            self._selected_key = key
            self._apply_selection()
        self.text.see(f"{idx + 1}.0")

    def clear(self, message: str = "") -> None:
        """Clear all symbols; ``message`` replaces "No symbols" (e.g. why the outline is off)."""
        self._empty_message = message
        self._symbols = []
        self._rows = []
        self._selected_key = None
        self._render()


class SymbolSearchDialog(tk.Toplevel):
    """Quick symbol search dialog (Ctrl+Shift+O style)."""

    def __init__(self, parent, symbols: List[Symbol],
                 on_select: Optional[Callable[[Symbol], None]] = None):
        """Initialize the dialog.

        Args:
            parent: Parent window
            symbols: List of symbols to search
            on_select: Callback when symbol is selected
        """
        super().__init__(parent)

        self.title("Go to Symbol")
        self.transient(parent)
        self.geometry("500x400")

        self._symbols = symbols
        self._on_select = on_select
        self._filtered_symbols: List[Symbol] = []

        self._create_widgets()
        self._filter_symbols("")

        # Center on parent
        self.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{x}+{y}")

        self.search_entry.focus_set()
        self.bind("<Escape>", lambda e: self.destroy())

    def _create_widgets(self) -> None:
        """Create dialog widgets."""
        main_frame = ttk.Frame(self, padding=10)
        main_frame.pack(fill="both", expand=True)

        # Search entry
        self.search_var = tk.StringVar(master=self)
        self.search_entry = ttk.Entry(main_frame, textvariable=self.search_var,
                                       font=("Monospace", 11))
        self.search_entry.pack(fill="x", pady=(0, 10))

        # Results list
        list_frame = ttk.Frame(main_frame)
        list_frame.pack(fill="both", expand=True)

        self.listbox = tk.Listbox(
            list_frame,
            font=("Monospace", 10),
            activestyle="dotbox",
            selectmode="single",
        )
        self.listbox.pack(side="left", fill="both", expand=True)

        scrollbar = ttk.Scrollbar(list_frame, orient="vertical",
                                   command=self.listbox.yview)
        scrollbar.pack(side="right", fill="y")
        self.listbox.configure(yscrollcommand=scrollbar.set)

        # Bindings
        self.search_var.trace_add("write", lambda *args: self._filter_symbols(self.search_var.get()))
        self.search_entry.bind("<Up>", self._move_selection_up)
        self.search_entry.bind("<Down>", self._move_selection_down)
        self.search_entry.bind("<Return>", self._select_current)
        self.listbox.bind("<Double-1>", self._select_current)

    def _filter_symbols(self, query: str) -> None:
        """Filter symbols by query."""
        self.listbox.delete(0, tk.END)
        self._filtered_symbols = []

        query_lower = query.lower()

        # Flatten symbols (include children)
        all_symbols = []
        for symbol in self._symbols:
            all_symbols.append(symbol)
            all_symbols.extend(symbol.descendants())

        # Filter and sort by relevance
        for symbol in all_symbols:
            if not query or query_lower in symbol.name.lower():
                self._filtered_symbols.append(symbol)

                # Format display
                icon = symbol.icon
                parent_info = f" ({symbol.parent})" if symbol.parent else ""
                line_info = f":{symbol.line}"

                display = f"[{icon}] {symbol.name}{symbol.signature}{parent_info}{line_info}"
                self.listbox.insert(tk.END, display)

        # Select first item
        if self._filtered_symbols:
            self.listbox.selection_set(0)

    def _move_selection_up(self, event) -> str:
        """Move selection up."""
        selection = self.listbox.curselection()
        if selection:
            new_idx = max(0, selection[0] - 1)
            self.listbox.selection_clear(0, tk.END)
            self.listbox.selection_set(new_idx)
            self.listbox.see(new_idx)
        return "break"

    def _move_selection_down(self, event) -> str:
        """Move selection down."""
        selection = self.listbox.curselection()
        if selection:
            new_idx = min(len(self._filtered_symbols) - 1, selection[0] + 1)
            self.listbox.selection_clear(0, tk.END)
            self.listbox.selection_set(new_idx)
            self.listbox.see(new_idx)
        return "break"

    def _select_current(self, event=None) -> None:
        """Select the current item."""
        selection = self.listbox.curselection()
        if selection and self._filtered_symbols:
            symbol = self._filtered_symbols[selection[0]]
            if self._on_select:
                self._on_select(symbol)
            self.destroy()
