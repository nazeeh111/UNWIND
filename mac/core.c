// Private, isolated CPython child. Only the signed application resources are on sys.path.
#include <Python.h>
#include <mach-o/dyld.h>
#include <limits.h>
#include <libgen.h>
#include <sys/stat.h>
#include <stdlib.h>
#include <stdio.h>

static void ok(PyStatus st) {
    if (PyStatus_Exception(st)) Py_ExitStatusException(st);
}
static void add(PyConfig *cfg, const char *root, const char *suffix) {
    char path[PATH_MAX];
    int n = snprintf(path, sizeof path, "%s/%s", root, suffix);
    if(n < 0 || n >= (int)sizeof path) exit(2);
    wchar_t *wide = Py_DecodeLocale(path, NULL);
    if(!wide) exit(2);
    ok(PyWideStringList_Append(&cfg->module_search_paths, wide));
    PyMem_RawFree(wide);
}
int main(int argc, char *argv[]) {
    umask(0077);
    char buf[PATH_MAX], real[PATH_MAX];
    uint32_t size=sizeof buf;
    if (_NSGetExecutablePath(buf, &size) || !realpath(buf,real)) return 2;
    char root[PATH_MAX];
    strlcpy(root,dirname(real),sizeof root);
    char *contents = dirname(root);
    PyPreConfig pre;
    PyPreConfig_InitIsolatedConfig(&pre);
    pre.utf8_mode=1;
    ok(Py_PreInitialize(&pre));
    PyConfig cfg;
    PyConfig_InitIsolatedConfig(&cfg);
    cfg.site_import=0;
    cfg.write_bytecode=0;
    cfg.parse_argv=0;
    cfg.module_search_paths_set=1;
    ok(PyConfig_SetBytesArgv(&cfg,argc,argv));
    ok(PyConfig_SetBytesString(&cfg,&cfg.home,contents));
    ok(PyConfig_SetBytesString(&cfg,&cfg.program_name,real));
    ok(PyConfig_SetString(&cfg,&cfg.run_module,L"unwind"));
    add(&cfg,contents,"Resources/core");
    add(&cfg,contents,"Resources/stdlib.zip");
    add(&cfg,contents,"Frameworks/modules");
    ok(Py_InitializeFromConfig(&cfg));
    PyConfig_Clear(&cfg);
    return Py_RunMain();
}
