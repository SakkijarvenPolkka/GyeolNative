// Generate a reproducible Markdown report from the exact observations.
import {verifyRuns} from './checks.mjs';
const fixed=(n,k=4)=>n===null?'—':n.toFixed(k);
const row=values=>'| '+values.join(' | ')+' |';
export function render(main,long){
  const {a,b,samples,extended,ratios}=verifyRuns(main,long);
  const bounds=key=>{
    const r=ratios.map(x=>x[key]);return fixed(Math.min(...r),2)+'–'+fixed(Math.max(...r),2);
  };
  const names={gyeol:'preview.10',previous:'preview.9',reference:'preview.10 reference',x64:'직접 작성한 x64',python:'CPython','python-builtin':'CPython sum(range(...))'};
  const lines=[
    '# 결 preview.10 성능 비교','',
    'Windows x64 노트북 한 대에서 정수·배열·동적 계획법 8개 과제를 측정했습니다. 같은 과제에서 가장 빠른 Python 구현의 중앙값을 결 중앙값으로 나누면 계산 시간은 '+bounds('calc')+'배, 총 실행 시간은 '+bounds('wall')+'배입니다. 이 비율은 아래 입력과 구현에만 적용됩니다.','',
    a.host.cpu+' · '+a.host.threads+'개 논리 프로세서 · '+a.host.platform+' '+a.host.kernel+' '+a.host.arch+' · '+a.host.python+' · Node.js '+a.host.node,'',
    '## 재현 조건','',
    '- [주 측정 원자료]('+main+') · '+a.start+' ~ '+a.finish+' UTC · '+a.samples+'개 표본',
    '- [긴 반복 원자료]('+long+') · '+b.start+' ~ '+b.finish+' UTC · '+b.samples+'개 표본',
    '- [실행기](run.mjs) · [Python 코드](python.py) · [두 x64 루프](x64.mjs) · [긴 반복](long.mjs) · [정답 계산](../tests/oracle.mjs) · [통계 검증](checks.mjs)',
    '- 각 측정은 새 프로세스를 사용합니다. 세 묶음에서 과제와 구현 순서를 순환하고, 일반 실행과 계측 실행 순서도 교대했습니다. 각 묶음 시작 시 각 구현의 일반·계측 실행을 한 번씩 예열하고 제외했습니다.',
    '- 빌드는 출력 파일을 매번 새로 만드는 전 과정으로, 실행 파일 생성과 프로세스 시작·종료를 포함합니다. 묶음당 3회씩 총 9회입니다. 결은 네이티브 CLI 기본 최적화 또는 명시한 reference입니다. 수작업 x64의 수치는 Node.js를 시작해 고정 루프를 조립하는 과정이며 컴파일러 성능의 직접 비교 대상은 아닙니다. Python은 별도 EXE 빌드가 없어 빈칸으로 표시했습니다.',
    '- 총 실행 시간은 빌드가 끝난 일반 EXE 또는 Python 스크립트 한 번의 시작, 입력, 계산, 결과 파이프, 종료를 포함합니다. 부모가 process.hrtime.bigint()로 측정합니다. 계산 시간은 별도 프로세스가 같은 함수를 한 번 예열한 뒤 두 번째 호출을 계측한 값입니다. 결과 x64는 Windows QueryPerformanceCounter, Python은 perf_counter_ns()입니다. 총 실행과 계산은 각각 15회로 서로 다른 표본입니다.',
    '- CPython은 -I -B -S, 기본 최적화, 단일 프로세스이며 외부 패키지를 쓰지 않았습니다. 삼각수는 명시적 반복과 내장 sum(range(...))를 함께 측정했습니다. sum32는 내장 sum을 사용합니다. 배열 갱신은 Python에서 수정 가능한 list를 바로 갱신합니다. 배낭 문제는 Python이 한 행에서 역순으로 갱신하고 결은 이전 행을 보존한 채 다음 행을 만듭니다.',
    '- 주 측정의 정답은 임의 정밀도 정수 및 독립적인 동적 계획법으로 대조했습니다. 모든 실제 결과는 i64 범위입니다. 결은 배열 인덱스 검사와 단언을 유지했습니다. CPU 고정, 전원 설정 변경, 백그라운드 부하 통제는 하지 않았습니다.','',
    '## 입력과 결과','',
    row(['과제','입력','반환값','계산 내용']),'|---|---|---:|---|'
  ];
  const description={triangular:'1부터 n까지 더하기',squares:'1부터 n까지 제곱합',multiples:'3 또는 5의 배수 합',
    sum32:'원소 32개짜리 배열 하나의 합을 반복',update4:'정수 카운터 네 칸의 가중합',scatter:'256칸 빈도표 갱신과 스냅샷 확인',
    route:'격자에서 오른쪽 또는 아래쪽으로 이동하는 최소 비용',packing:'0/1 배낭 문제의 최대 이익'};
  for(const [task,input] of Object.entries(a.inputs)){
    lines.push(row(['['+task+'](../examples/'+task+'.gy)',input.join(', '),samples.find(s=>s.task===task).result,description[task]]));
  }
  lines.push('','## 중앙값과 변동폭','',
    '단위는 밀리초입니다. 마지막 열의 구간은 계산 표본의 25~75백분위수입니다. 정렬 후 (표본 수 − 1) × 백분위 위치에서 선형 보간했습니다.','',
    row(['과제','구현','빌드','총 실행','계산','계산 중앙 50%']),'|---|---|---:|---:|---:|---|');
  for(const s of samples)lines.push(row([s.task,names[s.mode],fixed(s.build),fixed(s.wall),fixed(s.kernel),fixed(s.lo)+'–'+fixed(s.hi)]));
  lines.push('','## 최적화 대조','',
    '비교 구현의 중앙값을 기본 preview.10 중앙값으로 나눈 수치입니다. 1보다 크면 기본 preview.10 쪽 시간이 짧습니다. 삼각수와 제곱합은 두 버전의 일반 및 계측 PE가 각각 바이트 단위로 같습니다. 이 두 과제의 수치 차이는 측정 변동으로 해석하세요. packing은 preview.9의 8함수 한도를 초과하므로 preview.10의 reference 프로필을 사용했습니다.','',
    row(['과제','Python 계산 비율','Python 총 실행 비율','이전/대조 계산 비율','대조보다 짧은 묶음']),'|---|---:|---:|---:|---:|');
  for(const r of ratios)lines.push(row([r.name,fixed(r.calc,2),fixed(r.wall,2),fixed(r.prior,2),r.wins+' / 3']));
  lines.push('','## 수작업 x64와 긴 루프','',
    '명령을 직접 구성한 스칼라 루프 두 개와 결 소스에서 만든 루프를 비교합니다. 둘 다 같은 Windows 진입점과 출력·타이머를 쓰고, 일반·계측 바이너리의 SHA-256은 주 측정과 같습니다. x64 루프는 덧셈 또는 곱셈과 덧셈을 매 반복 직접 실행합니다. CPU별로 최고 속도를 내도록 튜닝한 어셈블리의 상한을 뜻하지 않습니다.','',
    '입력은 각각 120,000,000입니다. 제곱합은 부호 있는 i64로 감싼 결과를 검증했습니다. 다섯 묶음마다 각 구현을 한 번씩 예열한 뒤 총 실행과 계산을 각각 여섯 번 측정했습니다. 구현별로 각 30회입니다. 긴 루프에는 별도 빌드 시간이나 CPython 표본을 더하지 않았습니다.','',
    row(['과제','구현','반환값','총 실행','계산','계산 중앙 50%','묶음별 계산 중앙값']),'|---|---|---:|---:|---:|---|---|');
  for(const s of extended)lines.push(row([s.task,names[s.mode],s.result,fixed(s.wall),fixed(s.kernel),fixed(s.lo)+'–'+fixed(s.hi),s.groups.map(x=>fixed(x,2)).join(', ')]));
  lines.push('','## 다시 실행하기','',
    'Windows x64에서 Node.js 24와 설치된 64비트 CPython을 사용합니다. GYEOL_PYTHON은 python.exe의 절대 경로를 지정하는 선택적 프로세스 환경 변수입니다. 기본값은 사용자 로컬 Python 3.14 경로입니다.','',
    '~~~powershell','node .\\bootstrap.mjs','node .\\bootstrap.mjs --reference','node .\\bench\\run.mjs --probe','node .\\bench\\run.mjs','node .\\bench\\long.mjs','node .\\bench\\verify.mjs','~~~','',
    '기본 재측정은 비교용 reference를 씁니다. 원래 표와 같이 preview.9를 사용할 때는 --previous를 추가합니다. 공개 소스에서는 v0.2.0-preview.9 태그를 별도 폴더에서 빌드한 뒤 그 컴파일러 경로를 GYEOL_PREVIOUS로 지정합니다. 새 측정 파일은 시간에 따라 다른 이름으로 생성됩니다. verify.mjs는 이 문서에 연결된 원자료를 재검산합니다.','');
  return {markdown:lines.join('\n'),extended,summary:{rows:samples.length,samples:a.samples,longSamples:b.samples,tasks:ratios.length,
    calcRange:bounds('calc'),wallRange:bounds('wall'),reproducible:ratios.filter(r=>r.wins===3).map(r=>r.name)}};
}
