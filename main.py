"""
Technical Documentation Generator
Automatically generates comprehensive documentation from codebases
Author: Pranay M
"""

import os
import sys
import json
import ast
import re
from pathlib import Path
from datetime import datetime
from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table
from rich.markdown import Markdown
from rich.prompt import Prompt, Confirm
import ollama

console = Console()
MODEL = "llama3.2"

# ============= Code Parsers =============

class PythonParser:
    """Parse Python source files"""
    
    def parse(self, content: str, filename: str) -> dict:
        """Extract structure from Python code"""
        try:
            tree = ast.parse(content)
        except SyntaxError as e:
            return {"error": str(e), "filename": filename}
        
        result = {
            "filename": filename,
            "module_docstring": ast.get_docstring(tree),
            "imports": [],
            "classes": [],
            "functions": [],
            "global_variables": []
        }
        
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    result["imports"].append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                for alias in node.names:
                    result["imports"].append(f"{module}.{alias.name}")
        
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.ClassDef):
                class_info = self._parse_class(node)
                result["classes"].append(class_info)
            elif isinstance(node, ast.FunctionDef) or isinstance(node, ast.AsyncFunctionDef):
                func_info = self._parse_function(node)
                result["functions"].append(func_info)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        result["global_variables"].append({
                            "name": target.id,
                            "line": node.lineno
                        })
        
        return result
    
    def _parse_class(self, node: ast.ClassDef) -> dict:
        """Parse a class definition"""
        bases = []
        for base in node.bases:
            if isinstance(base, ast.Name):
                bases.append(base.id)
            elif isinstance(base, ast.Attribute):
                bases.append(f"{base.value.id}.{base.attr}" if isinstance(base.value, ast.Name) else base.attr)
        
        methods = []
        attributes = []
        
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                methods.append(self._parse_function(item))
            elif isinstance(item, ast.Assign):
                for target in item.targets:
                    if isinstance(target, ast.Name):
                        attributes.append(target.id)
        
        return {
            "name": node.name,
            "docstring": ast.get_docstring(node),
            "bases": bases,
            "methods": methods,
            "attributes": attributes,
            "line": node.lineno,
            "decorators": [self._get_decorator_name(d) for d in node.decorator_list]
        }
    
    def _parse_function(self, node) -> dict:
        """Parse a function definition"""
        args = []
        for arg in node.args.args:
            arg_info = {"name": arg.arg}
            if arg.annotation:
                arg_info["type"] = self._get_annotation(arg.annotation)
            args.append(arg_info)
        
        returns = None
        if node.returns:
            returns = self._get_annotation(node.returns)
        
        return {
            "name": node.name,
            "docstring": ast.get_docstring(node),
            "args": args,
            "returns": returns,
            "line": node.lineno,
            "is_async": isinstance(node, ast.AsyncFunctionDef),
            "decorators": [self._get_decorator_name(d) for d in node.decorator_list]
        }
    
    def _get_decorator_name(self, node) -> str:
        """Get decorator name"""
        if isinstance(node, ast.Name):
            return node.id
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                return node.func.id
            elif isinstance(node.func, ast.Attribute):
                return node.func.attr
        elif isinstance(node, ast.Attribute):
            return node.attr
        return "unknown"
    
    def _get_annotation(self, node) -> str:
        """Get type annotation as string"""
        if isinstance(node, ast.Name):
            return node.id
        elif isinstance(node, ast.Constant):
            return str(node.value)
        elif isinstance(node, ast.Subscript):
            if isinstance(node.value, ast.Name):
                return f"{node.value.id}[...]"
        return "Any"


class JavaScriptParser:
    """Parse JavaScript/TypeScript files"""
    
    def parse(self, content: str, filename: str) -> dict:
        """Extract structure from JS/TS code using regex patterns"""
        result = {
            "filename": filename,
            "imports": [],
            "exports": [],
            "classes": [],
            "functions": [],
            "variables": []
        }
        
        # Find imports
        import_patterns = [
            r'import\s+(?:{[^}]+}|\*\s+as\s+\w+|\w+)\s+from\s+[\'"]([^\'"]+)[\'"]',
            r'const\s+\w+\s*=\s*require\([\'"]([^\'"]+)[\'"]\)',
        ]
        for pattern in import_patterns:
            for match in re.finditer(pattern, content):
                result["imports"].append(match.group(1))
        
        # Find exports
        export_pattern = r'export\s+(?:default\s+)?(?:class|function|const|let|var)\s+(\w+)'
        for match in re.finditer(export_pattern, content):
            result["exports"].append(match.group(1))
        
        # Find classes
        class_pattern = r'class\s+(\w+)(?:\s+extends\s+(\w+))?\s*{'
        for match in re.finditer(class_pattern, content):
            result["classes"].append({
                "name": match.group(1),
                "extends": match.group(2),
                "line": content[:match.start()].count('\n') + 1
            })
        
        # Find functions
        func_patterns = [
            r'(?:async\s+)?function\s+(\w+)\s*\([^)]*\)',
            r'const\s+(\w+)\s*=\s*(?:async\s+)?\([^)]*\)\s*=>',
            r'const\s+(\w+)\s*=\s*(?:async\s+)?function',
        ]
        for pattern in func_patterns:
            for match in re.finditer(pattern, content):
                result["functions"].append({
                    "name": match.group(1),
                    "line": content[:match.start()].count('\n') + 1
                })
        
        return result


# ============= Documentation Generators =============

class AIDocGenerator:
    """Generate documentation using Llama AI"""
    
    def __init__(self):
        self.model = MODEL
    
    def generate_module_doc(self, parsed_data: dict) -> str:
        """Generate module-level documentation"""
        prompt = f"""You are a technical documentation expert. Generate comprehensive documentation for this Python module.

Module structure:
{json.dumps(parsed_data, indent=2, default=str)}

Generate documentation including:
1. Module Overview (what this module does)
2. Dependencies (list of imports)
3. Classes (description of each class and its purpose)
4. Functions (description of each function)
5. Usage Examples

Format as clean Markdown. Be concise but thorough."""

        response = ollama.generate(model=self.model, prompt=prompt)
        return response['response']
    
    def generate_function_doc(self, func_info: dict, context: str = "") -> str:
        """Generate detailed function documentation"""
        prompt = f"""Generate detailed documentation for this function:

Function: {func_info['name']}
Arguments: {json.dumps(func_info.get('args', []))}
Returns: {func_info.get('returns', 'None')}
Existing docstring: {func_info.get('docstring', 'None')}
Context: {context}

Generate:
1. Brief description
2. Parameter descriptions with types
3. Return value description
4. Example usage
5. Any potential exceptions

Format as Markdown."""

        response = ollama.generate(model=self.model, prompt=prompt)
        return response['response']
    
    def generate_class_doc(self, class_info: dict) -> str:
        """Generate detailed class documentation"""
        prompt = f"""Generate detailed documentation for this class:

Class: {class_info['name']}
Inherits from: {class_info.get('bases', [])}
Methods: {[m['name'] for m in class_info.get('methods', [])]}
Attributes: {class_info.get('attributes', [])}
Existing docstring: {class_info.get('docstring', 'None')}

Generate:
1. Class overview and purpose
2. Constructor parameters
3. Attributes description
4. Methods summary
5. Usage example

Format as Markdown."""

        response = ollama.generate(model=self.model, prompt=prompt)
        return response['response']
    
    def generate_readme(self, project_structure: dict) -> str:
        """Generate project README"""
        prompt = f"""Generate a comprehensive README.md for this project:

Project structure:
{json.dumps(project_structure, indent=2, default=str)}

Include:
1. Project title and badges
2. Description
3. Features
4. Installation instructions
5. Quick start guide
6. API reference overview
7. Configuration options
8. Contributing guidelines
9. License

Make it professional and developer-friendly."""

        response = ollama.generate(model=self.model, prompt=prompt)
        return response['response']
    
    def generate_api_reference(self, all_parsed: list) -> str:
        """Generate API reference documentation"""
        prompt = f"""Generate an API reference document from these parsed modules:

{json.dumps(all_parsed[:5], indent=2, default=str)}  # Limit for context

Create a structured API reference with:
1. Module index
2. Class reference (all classes with methods)
3. Function reference
4. Type definitions
5. Constants and configuration

Format as clean Markdown suitable for documentation sites."""

        response = ollama.generate(model=self.model, prompt=prompt)
        return response['response']


# ============= Project Scanner =============

class ProjectScanner:
    """Scan and analyze project structure"""
    
    SUPPORTED_EXTENSIONS = {
        '.py': PythonParser(),
        '.js': JavaScriptParser(),
        '.ts': JavaScriptParser(),
        '.jsx': JavaScriptParser(),
        '.tsx': JavaScriptParser(),
    }
    
    IGNORE_DIRS = {'.git', '__pycache__', 'node_modules', '.venv', 'venv', 'env', '.env', 'dist', 'build'}
    IGNORE_FILES = {'__init__.py'}
    
    def __init__(self, root_path: str):
        self.root = Path(root_path)
        self.parsed_files = []
        self.file_tree = {}
    
    def scan(self) -> dict:
        """Scan the entire project"""
        console.print(f"\n[cyan]Scanning project: {self.root}[/cyan]\n")
        
        with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}")) as progress:
            task = progress.add_task("Scanning files...", total=None)
            
            for file_path in self.root.rglob('*'):
                if file_path.is_file():
                    # Check if in ignored directory
                    if any(ignored in file_path.parts for ignored in self.IGNORE_DIRS):
                        continue
                    
                    if file_path.name in self.IGNORE_FILES:
                        continue
                    
                    ext = file_path.suffix
                    if ext in self.SUPPORTED_EXTENSIONS:
                        progress.update(task, description=f"Parsing {file_path.name}...")
                        self._parse_file(file_path)
        
        return {
            "root": str(self.root),
            "total_files": len(self.parsed_files),
            "files": self.parsed_files,
            "structure": self._build_tree()
        }
    
    def _parse_file(self, file_path: Path):
        """Parse a single file"""
        try:
            content = file_path.read_text(encoding='utf-8')
            parser = self.SUPPORTED_EXTENSIONS[file_path.suffix]
            parsed = parser.parse(content, str(file_path.relative_to(self.root)))
            parsed['size'] = len(content)
            parsed['lines'] = content.count('\n') + 1
            self.parsed_files.append(parsed)
        except Exception as e:
            console.print(f"[yellow]Warning: Could not parse {file_path}: {e}[/yellow]")
    
    def _build_tree(self) -> dict:
        """Build file tree structure"""
        tree = {}
        for parsed in self.parsed_files:
            parts = Path(parsed['filename']).parts
            current = tree
            for part in parts[:-1]:
                if part not in current:
                    current[part] = {}
                current = current[part]
            current[parts[-1]] = {
                "type": "file",
                "classes": len(parsed.get('classes', [])),
                "functions": len(parsed.get('functions', []))
            }
        return tree


# ============= Documentation Builder =============

class DocumentationBuilder:
    """Build complete documentation package"""
    
    def __init__(self, output_dir: str = "docs"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(exist_ok=True)
        self.ai_gen = AIDocGenerator()
    
    def build(self, project_data: dict):
        """Build complete documentation"""
        console.print("\n[bold green]Building Documentation[/bold green]\n")
        
        with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}")) as progress:
            # Generate README
            task = progress.add_task("Generating README...", total=None)
            readme = self.ai_gen.generate_readme(project_data)
            (self.output_dir / "README.md").write_text(readme)
            progress.update(task, description="README complete!")
            
            # Generate API reference
            progress.update(task, description="Generating API reference...")
            api_ref = self.ai_gen.generate_api_reference(project_data['files'])
            (self.output_dir / "API_REFERENCE.md").write_text(api_ref)
            
            # Generate module docs
            modules_dir = self.output_dir / "modules"
            modules_dir.mkdir(exist_ok=True)
            
            for file_data in project_data['files']:
                progress.update(task, description=f"Documenting {file_data['filename']}...")
                module_doc = self.ai_gen.generate_module_doc(file_data)
                
                # Create safe filename
                safe_name = file_data['filename'].replace('/', '_').replace('\\', '_')
                safe_name = safe_name.rsplit('.', 1)[0] + '.md'
                (modules_dir / safe_name).write_text(module_doc)
            
            # Generate index
            progress.update(task, description="Generating index...")
            self._generate_index(project_data)
            
            progress.update(task, description="Documentation complete!")
        
        return self.output_dir
    
    def _generate_index(self, project_data: dict):
        """Generate documentation index"""
        index_content = f"""# Documentation Index

Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

## Project Overview

- **Total Files**: {project_data['total_files']}
- **Root**: {project_data['root']}

## Documents

- [README](README.md)
- [API Reference](API_REFERENCE.md)

## Modules

"""
        for file_data in project_data['files']:
            safe_name = file_data['filename'].replace('/', '_').replace('\\', '_')
            safe_name = safe_name.rsplit('.', 1)[0] + '.md'
            index_content += f"- [{file_data['filename']}](modules/{safe_name})\n"
        
        (self.output_dir / "INDEX.md").write_text(index_content)


# ============= CLI Interface =============

def show_banner():
    """Display application banner"""
    banner = """
╔══════════════════════════════════════════════════════════════╗
║          📚 Technical Documentation Generator 📚              ║
║                  AI-Powered Code Documentation                ║
║                      Author: Pranay M                         ║
╚══════════════════════════════════════════════════════════════╝
    """
    console.print(Panel(banner, style="bold blue"))


def show_menu():
    """Display main menu"""
    table = Table(title="Main Menu", show_header=False, box=None)
    table.add_column("Option", style="cyan")
    table.add_column("Description")
    
    table.add_row("1", "📁 Scan & Document Project")
    table.add_row("2", "📄 Document Single File")
    table.add_row("3", "🔍 Generate Function Docs")
    table.add_row("4", "📦 Generate Class Docs")
    table.add_row("5", "📋 Generate README Only")
    table.add_row("6", "📊 Show Project Stats")
    table.add_row("0", "🚪 Exit")
    
    console.print(table)


def scan_and_document():
    """Scan project and generate documentation"""
    path = Prompt.ask("Enter project path", default=".")
    
    if not Path(path).exists():
        console.print("[red]Path does not exist![/red]")
        return
    
    scanner = ProjectScanner(path)
    project_data = scanner.scan()
    
    # Show summary
    console.print(f"\n[green]Found {project_data['total_files']} files[/green]")
    
    total_classes = sum(len(f.get('classes', [])) for f in project_data['files'])
    total_functions = sum(len(f.get('functions', [])) for f in project_data['files'])
    
    console.print(f"Classes: {total_classes}")
    console.print(f"Functions: {total_functions}")
    
    if Confirm.ask("\nGenerate documentation?"):
        output = Prompt.ask("Output directory", default="docs")
        builder = DocumentationBuilder(output)
        doc_path = builder.build(project_data)
        console.print(f"\n[bold green]Documentation generated at: {doc_path}[/bold green]")


def document_single_file():
    """Document a single file"""
    path = Prompt.ask("Enter file path")
    
    if not Path(path).exists():
        console.print("[red]File does not exist![/red]")
        return
    
    file_path = Path(path)
    ext = file_path.suffix
    
    parsers = {
        '.py': PythonParser(),
        '.js': JavaScriptParser(),
        '.ts': JavaScriptParser(),
    }
    
    if ext not in parsers:
        console.print(f"[red]Unsupported file type: {ext}[/red]")
        return
    
    content = file_path.read_text()
    parsed = parsers[ext].parse(content, file_path.name)
    
    ai_gen = AIDocGenerator()
    
    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}")) as progress:
        task = progress.add_task("Generating documentation...", total=None)
        doc = ai_gen.generate_module_doc(parsed)
    
    console.print("\n")
    console.print(Markdown(doc))
    
    if Confirm.ask("\nSave to file?"):
        output = file_path.stem + "_docs.md"
        Path(output).write_text(doc)
        console.print(f"[green]Saved to {output}[/green]")


def generate_function_docs():
    """Generate documentation for a specific function"""
    func_name = Prompt.ask("Function name")
    args = Prompt.ask("Arguments (comma-separated)", default="")
    returns = Prompt.ask("Return type", default="None")
    context = Prompt.ask("Additional context", default="")
    
    func_info = {
        "name": func_name,
        "args": [{"name": a.strip()} for a in args.split(",") if a.strip()],
        "returns": returns
    }
    
    ai_gen = AIDocGenerator()
    
    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}")) as progress:
        task = progress.add_task("Generating...", total=None)
        doc = ai_gen.generate_function_doc(func_info, context)
    
    console.print("\n")
    console.print(Markdown(doc))


def generate_class_docs():
    """Generate documentation for a class"""
    class_name = Prompt.ask("Class name")
    bases = Prompt.ask("Base classes (comma-separated)", default="")
    methods = Prompt.ask("Methods (comma-separated)", default="")
    attrs = Prompt.ask("Attributes (comma-separated)", default="")
    
    class_info = {
        "name": class_name,
        "bases": [b.strip() for b in bases.split(",") if b.strip()],
        "methods": [{"name": m.strip()} for m in methods.split(",") if m.strip()],
        "attributes": [a.strip() for a in attrs.split(",") if a.strip()]
    }
    
    ai_gen = AIDocGenerator()
    
    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}")) as progress:
        task = progress.add_task("Generating...", total=None)
        doc = ai_gen.generate_class_doc(class_info)
    
    console.print("\n")
    console.print(Markdown(doc))


def generate_readme_only():
    """Generate README for a project"""
    path = Prompt.ask("Enter project path", default=".")
    
    scanner = ProjectScanner(path)
    project_data = scanner.scan()
    
    ai_gen = AIDocGenerator()
    
    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}")) as progress:
        task = progress.add_task("Generating README...", total=None)
        readme = ai_gen.generate_readme(project_data)
    
    console.print("\n")
    console.print(Markdown(readme))
    
    if Confirm.ask("\nSave README.md?"):
        Path("README.md").write_text(readme)
        console.print("[green]Saved README.md[/green]")


def show_project_stats():
    """Show project statistics"""
    path = Prompt.ask("Enter project path", default=".")
    
    scanner = ProjectScanner(path)
    project_data = scanner.scan()
    
    table = Table(title="Project Statistics")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")
    
    table.add_row("Total Files", str(project_data['total_files']))
    
    total_lines = sum(f.get('lines', 0) for f in project_data['files'])
    table.add_row("Total Lines", str(total_lines))
    
    total_classes = sum(len(f.get('classes', [])) for f in project_data['files'])
    table.add_row("Total Classes", str(total_classes))
    
    total_functions = sum(len(f.get('functions', [])) for f in project_data['files'])
    table.add_row("Total Functions", str(total_functions))
    
    # Language breakdown
    extensions = {}
    for f in project_data['files']:
        ext = Path(f['filename']).suffix
        extensions[ext] = extensions.get(ext, 0) + 1
    
    for ext, count in extensions.items():
        table.add_row(f"Files ({ext})", str(count))
    
    console.print(table)


def main():
    """Main entry point"""
    show_banner()
    
    # Check Ollama
    try:
        ollama.list()
    except Exception:
        console.print("[red]Error: Ollama not running. Start with: ollama serve[/red]")
        sys.exit(1)
    
    while True:
        show_menu()
        choice = Prompt.ask("\nSelect option", default="0")
        
        if choice == "0":
            console.print("[yellow]Goodbye![/yellow]")
            break
        elif choice == "1":
            scan_and_document()
        elif choice == "2":
            document_single_file()
        elif choice == "3":
            generate_function_docs()
        elif choice == "4":
            generate_class_docs()
        elif choice == "5":
            generate_readme_only()
        elif choice == "6":
            show_project_stats()
        else:
            console.print("[red]Invalid option[/red]")
        
        console.print("\n" + "="*60 + "\n")


if __name__ == "__main__":
    main()
