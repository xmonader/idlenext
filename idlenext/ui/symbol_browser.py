"""Symbol browser for navigating code structure."""

import ast
import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable, List, Dict
from dataclasses import dataclass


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


class SymbolBrowser(ttk.Frame):
    """Widget for browsing code symbols (outline view)."""

    def __init__(self, parent, on_symbol_select: Optional[Callable[[int, int], None]] = None,
                 **kwargs):
        """Initialize the symbol browser.

        Args:
            parent: Parent widget
            on_symbol_select: Callback (line, column) when symbol is selected
        """
        super().__init__(parent, **kwargs)

        self._on_symbol_select = on_symbol_select
        self._symbols: List[Symbol] = []
        self._extractor = SymbolExtractor()
        self._node_to_symbol: Dict[str, Symbol] = {}  # node_id -> Symbol

        self._create_widgets()
        self._bind_events()

    def _create_widgets(self) -> None:
        """Create browser widgets."""
        # Header
        header_frame = ttk.Frame(self)
        header_frame.pack(fill="x", padx=5, pady=5)

        ttk.Label(header_frame, text="Outline", font=("Sans", 10, "bold")).pack(side="left")

        # Filter entry
        self.filter_var = tk.StringVar()
        self.filter_entry = ttk.Entry(header_frame, textvariable=self.filter_var, width=15)
        self.filter_entry.pack(side="right", padx=5)
        ttk.Label(header_frame, text="Filter:").pack(side="right")

        # Treeview
        tree_frame = ttk.Frame(self)
        tree_frame.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(tree_frame, show="tree", selectmode="browse")
        self.tree.pack(side="left", fill="both", expand=True)

        scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        scrollbar.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scrollbar.set)

        # Configure tags for different symbol types
        self.tree.tag_configure("class", foreground="#0000CC")
        self.tree.tag_configure("function", foreground="#006600")
        self.tree.tag_configure("method", foreground="#006600")
        self.tree.tag_configure("variable", foreground="#666666")
        self.tree.tag_configure("constant", foreground="#CC6600")
        self.tree.tag_configure("import", foreground="#999999")

    def _bind_events(self) -> None:
        """Bind events."""
        self.tree.bind("<Double-1>", self._on_double_click)
        self.tree.bind("<Return>", self._on_return)
        self.filter_var.trace_add("write", lambda *args: self._filter_symbols())

    def update_symbols(self, source: str) -> None:
        """Update symbols from source code.

        Args:
            source: Python source code
        """
        self._symbols = self._extractor.extract(source)
        self._populate_tree()

    def _populate_tree(self, filter_text: str = "") -> None:
        """Populate the tree with symbols."""
        self.tree.delete(*self.tree.get_children())
        self._node_to_symbol.clear()

        filter_text = filter_text.lower()

        # Group symbols by type
        imports = []
        constants = []
        variables = []
        functions = []
        classes = []

        for symbol in self._symbols:
            if filter_text and filter_text not in symbol.name.lower() and not (
                    symbol.type == 'class'
                    and any(filter_text in c.name.lower() for c in symbol.descendants())):
                continue

            if symbol.type == 'import':
                imports.append(symbol)
            elif symbol.type == 'constant':
                constants.append(symbol)
            elif symbol.type == 'variable':
                variables.append(symbol)
            elif symbol.type == 'function':
                functions.append(symbol)
            elif symbol.type == 'class':
                classes.append(symbol)

        # Add sections
        if imports and not filter_text:
            imports_node = self.tree.insert("", "end", text="Imports", open=False,
                                             tags=("section",))
            for sym in imports:
                self._add_symbol(imports_node, sym)

        if constants:
            for sym in constants:
                self._add_symbol("", sym)

        if variables and not filter_text:
            for sym in variables:
                self._add_symbol("", sym)

        if functions:
            for sym in functions:
                self._add_symbol("", sym)

        if classes:
            for sym in classes:
                class_node = self._add_symbol("", sym)
                self._add_children(class_node, sym, filter_text)

    def _add_children(self, node: str, symbol: Symbol, filter_text: str) -> None:
        """Add members of `symbol` (recursing into nested classes)."""
        for child in symbol.children:
            if filter_text and filter_text not in child.name.lower() and not any(
                    filter_text in d.name.lower() for d in child.descendants()):
                continue
            child_node = self._add_symbol(node, child)
            self._add_children(child_node, child, filter_text)

    def _add_symbol(self, parent: str, symbol: Symbol) -> str:
        """Add a symbol to the tree.

        Returns the node ID.
        """
        # Format display text
        icon = symbol.icon
        if symbol.signature:
            text = f"[{icon}] {symbol.name}{symbol.signature}"
        else:
            text = f"[{icon}] {symbol.name}"

        # Truncate if too long
        if len(text) > 50:
            text = text[:47] + "..."

        node_id = self.tree.insert(
            parent, "end",
            text=text,
            tags=(symbol.type,),
            open=True,
        )

        # Store symbol data in dictionary
        self._node_to_symbol[node_id] = symbol

        return node_id

    def _filter_symbols(self) -> None:
        """Filter symbols based on filter text."""
        filter_text = self.filter_var.get()
        self._populate_tree(filter_text)

    def _on_double_click(self, event) -> None:
        """Handle double-click to navigate to symbol."""
        self._navigate_to_selected()

    def _on_return(self, event) -> None:
        """Handle return key to navigate to symbol."""
        self._navigate_to_selected()

    def _navigate_to_selected(self) -> None:
        """Navigate to the selected symbol."""
        selection = self.tree.selection()
        if not selection:
            return

        item = selection[0]

        # Get symbol from dictionary
        symbol = self._node_to_symbol.get(item)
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

    def select_symbol_at_line(self, line: int) -> None:
        """Select the symbol at the given line in the tree.

        Args:
            line: Line number
        """
        symbol = self.get_symbol_at_line(line)
        if not symbol:
            return

        # Find and select the tree item
        item = next((n for n, sym in self._node_to_symbol.items() if sym is symbol), None)
        if item:
            parent = self.tree.parent(item)
            if parent:
                self.tree.item(parent, open=True)
            self.tree.selection_set(item)
            self.tree.see(item)

    def clear(self) -> None:
        """Clear all symbols."""
        self.tree.delete(*self.tree.get_children())
        self._symbols = []
        self._node_to_symbol.clear()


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
        self.search_var = tk.StringVar()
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
