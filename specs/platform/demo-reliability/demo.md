# Classroom walkthrough

Use PowerShell from the repository root on the computer holding the saved jobs. These local folders are private and excluded from Git. This is a demonstration of saved provider results, not a fresh search.

## 1. Explain the question

Can adaptive retrieval reduce hallucinations in retrieval-augmented question answering while using fewer retrieval calls than fixed retrieval?

The system finds studies, reads their evidence, compares findings, proposes a gap, then searches for papers that could disprove it. The final decision applies only to the examined evidence.

## 2. Show a saved decision and its references

```powershell
$folder = '.local/m3-live-yksm0azc'
$answer = Get-Content "$folder/verify.json" -Raw -Encoding utf8 | ConvertFrom-Json
$answer.final.PSObject.Properties | ForEach-Object {
    $item = $_.Value
    $revision = $answer.revisions | Where-Object { $_.id -eq $item.decision.revision_id }
    [PSCustomObject]@{
        Claim = $revision.claim
        Decision = $item.decision.outcome
        Reason = if ($item.decision.reason -match '[.!?]$') { $item.decision.reason } else { 'Saved explanation may be incomplete. Check the evidence IDs.' }
        Evidence = $item.evidence_tier
        SupportingIDs = $item.decision.supporting_ids -join ', '
    }
} | Format-List
```

Explain the first result. The paper acknowledges that intermediate generated answers can be wrong. That supports a reliability concern. It does not demonstrate that a new method reduces hallucinations. The second result concerns the cost of generating training data, a separate question from inference-time retrieval calls.

The old M3 explanations end mid-sentence. The command flags them instead of completing them. The original JSON is unchanged. To show the other result, change the folder to `.local/m4-live-l55r8zzh`. It reached the round cap and the revised wording was never checked. Point out the incomplete historical revision and the uncertain decision.

## 3. Show why answers can change

```powershell
$env:PYTHONPATH = 'src'
python -m research_gap.consistency .local/m3-live-yksm0azc .local/m4-live-l55r8zzh
```

Both runs used Sol and selected 25 studies. Sixteen appeared in both shortlists. The overlap score divides the 16 shared studies by 34 distinct studies. Exact text overlap ignores case and whitespace, but cannot recognize paraphrases. The two runs used different software versions and provider conditions. This is a historical comparison, not a controlled estimate of repeatability.

## 4. Demonstrate the safeguards

```powershell
$env:PYTHONPATH = 'src;tests'
python -m unittest -v test_demo_reliability verification.test_workflow.CliTests.test_rounds_one verification.test_critic.ValidatorTests.test_cutoff_and_final_round_cannot_create_an_unchecked_revision
```

These checks use fixtures. Explain that after the final search, a new wording would require a new search. The assistant leaves the claim uncertain if it cannot check it. A fresh live run can also return no candidates. Never promise a particular number of gaps.
