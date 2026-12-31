// Applies a names file (address, name, comment; tab-separated) from tools/symbols/ to the open program.
// Existing names and comments are kept: where a name is already set, the new one is added as a second label.
// Only lines in the "wrong names" section replace a name, and only if it is still the one in the fourth column.
// Lines in the "corrected comments" section go in front of the comment that is there.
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
    int before=count(), named=0, second=0, same=0, data=0, noted=0, missing=0, renamed=0; boolean funcs=true, wrong=false, fix=false;
    for(String l:Files.readAllLines(Paths.get(file))){
      if(l.startsWith("#")){
        fix=l.equals("# corrected comments");
        if(l.equals("# functions")){ funcs=true; wrong=false; }
        else if(l.equals("# wrong names")) wrong=true;
        else if(l.startsWith("# variables")){ funcs=false; wrong=false; }
        continue;
      }
      String[] p=l.split("\t",-1); if(p.length<2) continue;
      Address a=toAddr(Long.parseLong(p[0],16));
      if(fix){
        String old=L.getComment(CodeUnit.PLATE_COMMENT,a);
        if(old==null||!old.startsWith(p[2])){ L.setComment(a,CodeUnit.PLATE_COMMENT,old==null?p[2]:p[2]+"\n\n"+old); noted++; }
        continue;
      }
      Function f=F.getFunctionAt(a); Symbol s=S.getPrimarySymbol(a);
      if(S.getSymbol(p[1],a,currentProgram.getGlobalNamespace())!=null){ same++; continue; }
      if(wrong){
        Symbol o=S.getSymbol(p[3],a,currentProgram.getGlobalNamespace()); String old=L.getComment(CodeUnit.PLATE_COMMENT,a);
        if(o!=null){ o.setName(p[1],SourceType.USER_DEFINED); renamed++; }
        else if(f!=null && s.getSource()==SourceType.DEFAULT){ f.setName(p[1],SourceType.USER_DEFINED); named++; }
        else if(s==null||s.getSource()==SourceType.DEFAULT){ S.createLabel(a,p[1],SourceType.USER_DEFINED); data++; }
        else { println("NOT RENAMED "+a+" "+s.getName()+" / "+p[1]); second++; S.createLabel(a,p[1],SourceType.USER_DEFINED); }
        String note=p[2]+(o!=null?" (was named "+p[3]+")":"");
        L.setComment(a,CodeUnit.PLATE_COMMENT,old==null?note:note+"\n\nOlder comment:\n"+old); noted++;
        continue;
      }
      if(funcs && f==null){ println("NO FUNCTION "+a+" "+p[1]); missing++; continue; }
      if(funcs && s.getSource()==SourceType.DEFAULT){ f.setName(p[1],SourceType.USER_DEFINED); named++; }
      else if(!funcs && (s==null||s.getSource()==SourceType.DEFAULT)){ S.createLabel(a,p[1],SourceType.USER_DEFINED); data++; }
      else { S.createLabel(a,p[1],SourceType.USER_DEFINED); second++; println("SECOND "+a+" "+s.getName()+" / "+p[1]); }
      if(p.length>2 && !p[2].isEmpty() && L.getComment(CodeUnit.PLATE_COMMENT,a)==null){ L.setComment(a,CodeUnit.PLATE_COMMENT,p[2]); noted++; }
    }
    println("RESULT functions named "+named+", renamed "+renamed+", second labels "+second+", variables "+data+", already there "+same+", comments "+noted+", missing "+missing+"; named functions "+before+" -> "+count());
  }
  int count(){ int n=0; for(Function f:currentProgram.getFunctionManager().getFunctions(true)) if(f.getSymbol().getSource()!=SourceType.DEFAULT) n++; return n; }
}
