// Applies a names file (address, name, comment; tab-separated) from tools/symbols/ to the open program.
// Existing names and comments are kept: where a name is already set, the new one is added as a second label.
// Argument: the names file. Undo is one step.
//@category ICOM
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
import java.nio.file.*;
public class ApplySymbols extends GhidraScript {
  public void run() throws Exception {
    String file=getScriptArgs().length>0?getScriptArgs()[0]:askFile("Names file","Apply").getPath();
    SymbolTable S=currentProgram.getSymbolTable(); FunctionManager F=currentProgram.getFunctionManager(); Listing L=currentProgram.getListing();
    int before=count(), named=0, second=0, same=0, data=0, noted=0, missing=0; boolean funcs=true;
    for(String l:Files.readAllLines(Paths.get(file))){
      if(l.startsWith("#")){ if(l.contains("variables")) funcs=false; continue; }
      String[] p=l.split("\t",-1); if(p.length<2) continue;
      Address a=toAddr(Long.parseLong(p[0],16)); Function f=F.getFunctionAt(a); Symbol s=S.getPrimarySymbol(a);
      if(funcs && f==null){ println("NO FUNCTION "+a+" "+p[1]); missing++; continue; }
      if(S.getSymbol(p[1],a,currentProgram.getGlobalNamespace())!=null){ same++; continue; }
      if(funcs && s.getSource()==SourceType.DEFAULT){ f.setName(p[1],SourceType.USER_DEFINED); named++; }
      else if(!funcs && (s==null||s.getSource()==SourceType.DEFAULT)){ S.createLabel(a,p[1],SourceType.USER_DEFINED); data++; }
      else { S.createLabel(a,p[1],SourceType.USER_DEFINED); second++; println("SECOND "+a+" "+s.getName()+" / "+p[1]); }
      if(p.length>2 && !p[2].isEmpty() && L.getComment(CodeUnit.PLATE_COMMENT,a)==null){ L.setComment(a,CodeUnit.PLATE_COMMENT,p[2]); noted++; }
    }
    println("RESULT functions named "+named+", second labels "+second+", variables "+data+", already there "+same+", comments "+noted+", missing "+missing+"; named functions "+before+" -> "+count());
  }
  int count(){ int n=0; for(Function f:currentProgram.getFunctionManager().getFunctions(true)) if(f.getSymbol().getSource()!=SourceType.DEFAULT) n++; return n; }
}
